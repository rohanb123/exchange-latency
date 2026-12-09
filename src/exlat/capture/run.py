"""Per-venue capture process with the fan-out experiment schedule.

Design (pre-registered, see config/analysis.json):
  * K identical connections ("slots") to the same venue, same subscriptions.
  * Time is cut into blocks of `block_s` seconds. At the start of each block all
    slots are (re)connected one at a time in a random permutation, `spacing_s`
    apart. The permutation is drawn from a seeded RNG and logged, so the
    subscribe order is randomized independently of slot id, remote IP, etc.
  * Within a block a dead/stale slot is reconnected (logged with reason); the
    analysis can exclude such slots for that block.
"""
from __future__ import annotations

import asyncio
import gc
import json
import os
import platform
import random
import signal
import socket
import ssl
import sys
import time

from ..timeutil import MONO_SOURCE, now_mono_ns, now_real_ns
from .protocol import FeedProtocol
from .venues import VENUES, Venue, kraken_ping
from .writer import Writer


class SlotConn:
    def __init__(self):
        self.proto: FeedProtocol | None = None


class VenueCapture:
    def __init__(self, venue: Venue, run_dir: str, duration_s: float, k: int, block_s: float,
                 spacing_s: float, seed: int, keylog: str | None = None):
        self.v = venue
        self.run_dir = run_dir
        self.duration_s = duration_s
        self.k = k
        self.block_s = block_s
        self.spacing_s = spacing_s
        self.rng = random.Random(seed)
        self.seed = seed
        self.writer = Writer(run_dir, venue.name)
        self.conn_seq = 0
        self.ping_seq = 0
        self.block = -1
        self.ssl_ctx = ssl.create_default_context()
        if venue.cafile:
            self.ssl_ctx.load_verify_locations(venue.cafile)
        if keylog:
            self.ssl_ctx.keylog_filename = keylog
        self.slots: list[FeedProtocol | None] = [None] * k
        self.stop_at_mono = 0
        self.last_connect_mono = 0

    # ------------------------------------------------------------------
    def rec(self, **d):
        d.setdefault("tr", now_real_ns())
        d.setdefault("tm", now_mono_ns())
        self.writer.rec(d)

    async def _rate_gate(self):
        # never more than one connection attempt per second per venue
        gap = 1_000_000_000 - (now_mono_ns() - self.last_connect_mono)
        if gap > 0:
            await asyncio.sleep(gap / 1e9)
        self.last_connect_mono = now_mono_ns()

    async def connect_slot(self, slot: int, rank: int, why: str, prev: str | None = None) -> FeedProtocol | None:
        await self._rate_gate()
        loop = asyncio.get_running_loop()
        self.conn_seq += 1
        cid = f"{self.v.short}-{self.conn_seq:04d}"
        t_start = now_real_ns()
        sub_times: list[int] = []

        def on_open(p: FeedProtocol):
            for s in self.v.subscribe:
                sub_times.append(p.send_text(s))
            self.rec(k="sub", c=p.conn_id, t_sub=sub_times[:], n=len(sub_times))

        try:
            infos = await loop.getaddrinfo(self.v.host, self.v.port, family=socket.AF_INET, type=socket.SOCK_STREAM)
            addrs = sorted({i[4][0] for i in infos})
            rip = self.rng.choice(addrs)  # randomize edge IP choice too, logged
            transport, proto = await asyncio.wait_for(loop.create_connection(
                lambda: FeedProtocol(cid, self.v.host, self.v.path, self.writer.put, on_open),
                host=rip, port=self.v.port, ssl=self.ssl_ctx, server_hostname=self.v.host), timeout=15)
        except Exception as e:  # noqa: BLE001
            self.rec(k="conn_fail", c=cid, venue=self.v.name, slot=slot, why=why, err=repr(e), t_start_real=t_start)
            return None
        sslobj = transport.get_extra_info("ssl_object")
        lip, lport = transport.get_extra_info("sockname")[:2]
        rip_, rport = transport.get_extra_info("peername")[:2]
        self.rec(k="conn", c=cid, venue=self.v.name, host=self.v.host, slot=slot, block=self.block, rank=rank,
                 lip=lip, lport=lport, rip=rip_, rport=rport, dns=addrs,
                 tls=sslobj.version() if sslobj else None, cipher=sslobj.cipher()[0] if sslobj else None,
                 t_start_real=t_start, t_open_real=now_real_ns(), prev=prev, why=why)
        self.slots[slot] = proto
        asyncio.get_running_loop().create_task(self._watch(slot, proto))
        return proto

    async def _watch(self, slot: int, proto: FeedProtocol):
        reason = await proto.closed
        self.rec(k="close", c=proto.conn_id, slot=slot, block=self.block, why=reason,
                 n_reads=proto.read_id)
        if self.slots[slot] is proto:
            self.slots[slot] = None
            if now_mono_ns() < self.stop_at_mono and not getattr(proto, "_rotating", False):
                # in-block reconnect with backoff
                delay = 1.0
                while now_mono_ns() < self.stop_at_mono and self.slots[slot] is None:
                    await asyncio.sleep(delay * (1 + 0.2 * self.rng.random()))
                    p = await self.connect_slot(slot, rank=-1, why="reconnect:" + reason[:80], prev=proto.conn_id)
                    if p:
                        break
                    delay = min(delay * 2, 30.0)

    async def _staleness(self):
        while True:
            await asyncio.sleep(1.0)
            now = now_mono_ns()
            for slot, p in enumerate(self.slots):
                if p and p.opened and now - p.last_read_mono > 10_000_000_000:
                    p.close_reason = "stale"
                    p.close(1001)

    async def _app_ping(self):
        if not self.v.app_ping_s:
            return
        while True:
            await asyncio.sleep(self.v.app_ping_s)
            for slot, p in enumerate(self.slots):
                if p and p.opened and p.transport and not p.transport.is_closing():
                    self.ping_seq += 1
                    t1 = p.send_text(kraken_ping(self.ping_seq))
                    self.rec(k="ping", c=p.conn_id, req=self.ping_seq, t1=t1)

    async def _loopmon(self):
        over_hist = [0] * 8  # <0.2ms, <0.5, <1, <2, <5, <10, <50, >=50 ms
        edges = [200_000, 500_000, 1_000_000, 2_000_000, 5_000_000, 10_000_000, 50_000_000]
        last_flush = now_mono_ns()
        while True:
            t0 = now_mono_ns()
            await asyncio.sleep(0.001)
            over = now_mono_ns() - t0 - 1_000_000
            b = 0
            while b < 7 and over >= edges[b]:
                b += 1
            over_hist[b] += 1
            if over > 200_000:
                self.rec(k="loop", over_ns=over)
            if t0 - last_flush > 60_000_000_000:
                self.rec(k="loophist", edges_ns=edges, counts=over_hist)
                over_hist = [0] * 8
                last_flush = t0

    def _request_stop(self):
        self.stop_at_mono = now_mono_ns()
        self.rec(k="stop_signal")
        self.stop_evt.set()

    async def run(self):
        self.writer.start()
        self.rec(k="meta", venue=self.v.name, k_slots=self.k, block_s=self.block_s, spacing_s=self.spacing_s,
                 seed=self.seed, python=sys.version, platform=platform.platform(), mono=MONO_SOURCE,
                 subscribe=self.v.subscribe, gc="frozen+disabled")
        gc.collect()
        gc.freeze()
        gc.disable()
        self.stop_at_mono = now_mono_ns() + int(self.duration_s * 1e9)
        self.stop_evt = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self._request_stop)
            except (NotImplementedError, RuntimeError):
                pass
        tasks = [asyncio.create_task(c()) for c in (self._staleness, self._app_ping, self._loopmon)]
        try:
            while now_mono_ns() < self.stop_at_mono:
                self.block += 1
                # close all slots from the previous block
                for slot, p in enumerate(self.slots):
                    if p:
                        p._rotating = True
                        self.slots[slot] = None
                        p.close(1000)
                if self.block > 0:
                    await asyncio.sleep(2.0)
                perm = list(range(self.k))
                self.rng.shuffle(perm)
                self.rec(k="block", block=self.block, perm=perm)
                block_end = min(self.stop_at_mono, now_mono_ns() + int(self.block_s * 1e9))
                for rank, slot in enumerate(perm):
                    await self.connect_slot(slot, rank, why=f"block{self.block}")
                    await asyncio.sleep(max(0.0, self.spacing_s - 1.0))
                rem = (block_end - now_mono_ns()) / 1e9
                if rem > 0:
                    try:
                        await asyncio.wait_for(self.stop_evt.wait(), timeout=rem)
                    except asyncio.TimeoutError:
                        pass
        finally:
            for slot, p in enumerate(self.slots):
                if p:
                    p._rotating = True
                    p.close(1000)
            await asyncio.sleep(1.0)
            for t in tasks:
                t.cancel()
            self.rec(k="end", dropped=self.writer.dropped)
            gc.enable()
            self.writer.stop()


def main_capture(venue, run_id: str, duration: float, k: int, block_s: float, spacing_s: float,
                 seed: int, data_dir: str = "data", keylog: str | None = None) -> int:
    run_dir = os.path.join(data_dir, "raw", run_id)
    os.makedirs(run_dir, exist_ok=True)
    vobj = venue if isinstance(venue, Venue) else VENUES[venue]
    venue = vobj.name
    cap = VenueCapture(vobj, run_dir, duration, k, block_s, spacing_s, seed, keylog)
    try:
        asyncio.run(cap.run())
    except KeyboardInterrupt:
        pass
    with open(os.path.join(run_dir, f"{venue}-summary.json"), "w") as f:
        json.dump({"venue": venue, "dropped": cap.writer.dropped, "written": cap.writer.written,
                   "connections": cap.conn_seq, "blocks": cap.block + 1}, f)
    return 0
