"""Ground-truth simulated exchange feed (TLS WebSocket server) with HIDDEN mechanics.

The analysis pipeline is never told these parameters. They are written to a sealed
truth file at shutdown so the report can compare what the pipeline inferred with what
was actually built in.

Hidden mechanics (defaults; overridable for experiments):
  * book: timer-batched; flushes on a wall-clock-anchored grid every BOOK_PERIOD_MS,
    only if the book changed since the last flush; message timestamp = flush time.
  * trades: event-driven Poisson arrivals, sent immediately, timestamp = event time.
  * heartbeat: every 1000 ms, wall-clock anchored.
  * fan-out: each message is written to subscribers in SUBSCRIPTION ORDER with a
    busy-wait of FANOUT_GAP_US between consecutive subscribers (a serial send loop).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import math
import random
import signal
import ssl
import time

from . import wsframe

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def now_ns():
    return time.clock_gettime_ns(time.CLOCK_REALTIME)


def spin_us(us: float):
    end = time.perf_counter_ns() + int(us * 1000)
    while time.perf_counter_ns() < end:
        pass


class Sub(asyncio.Protocol):
    def __init__(self, ex):
        self.ex = ex
        self.buf = bytearray()
        self.open = False
        self.parser = wsframe.ClientParser(b"")
        self.parser.open = True
        self.subscribed = False

    def connection_made(self, transport):
        self.t = transport

    def data_received(self, data):
        if not self.open:
            self.buf += data
            i = self.buf.find(b"\r\n\r\n")
            if i < 0:
                return
            req = self.buf[:i].decode("latin-1")
            rest = bytes(self.buf[i + 4:])
            key = ""
            for ln in req.split("\r\n"):
                if ln.lower().startswith("sec-websocket-key:"):
                    key = ln.split(":", 1)[1].strip()
            acc = base64.b64encode(hashlib.sha1(key.encode() + GUID).digest()).decode()
            self.t.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode())
            self.open = True
            data = rest
        for ev in self.parser.feed(data):
            if ev[0] == "msg" and not self.subscribed:
                self.subscribed = True
                self.ex.subs.append(self)
                if self.ex.a.per_conn_timer:
                    self.timer_task = asyncio.get_event_loop().create_task(self.ex.sub_timer(self))
                self.ex.sub_log.append({"t_ns": now_ns(), "peer": self.t.get_extra_info("peername")})
            elif ev[0] == "close":
                self.t.close()

    def connection_lost(self, exc):
        if self in self.ex.subs:
            self.ex.subs.remove(self)
        t = getattr(self, "timer_task", None)
        if t:
            t.cancel()

    def send(self, frame: bytes):
        if not self.t.is_closing():
            self.t.write(frame)


class Exchange:
    def __init__(self, a):
        self.a = a
        self.rng = random.Random(a.seed)
        self.subs: list[Sub] = []
        self.sub_log = []
        self.mid = 50000.0
        self.dirty = False
        self.dirty_subs: set = set()
        self.sub_phases_ms: list = []
        self.trade_id = 0
        self.n_book = 0
        self.n_trade = 0

    def broadcast(self, obj):
        frame = wsframe.encode_server_frame(wsframe.OP_TEXT, json.dumps(obj, separators=(",", ":")).encode())
        subs = list(self.subs)
        if self.a.fanout_order == "random":
            self.rng.shuffle(subs)
        elif self.a.fanout_order == "reverse":
            subs.reverse()
        for i, s in enumerate(subs):
            if i:
                spin_us(self.a.fanout_gap_us)
            s.send(frame)

    def bbo(self):
        return [[round(self.mid - 0.5, 1), 1.0]], [[round(self.mid + 0.5, 1), 1.0]]

    async def book_changes(self):
        while True:
            await asyncio.sleep(self.rng.expovariate(self.a.book_change_rate))
            self.mid += self.rng.choice((-0.5, 0.5))
            self.dirty = True
            self.dirty_subs = set(self.subs)

    async def trades(self):
        while True:
            await asyncio.sleep(self.rng.expovariate(self.a.trade_rate))
            side = self.rng.choice(("buy", "sell"))
            self.mid += 0.5 if side == "buy" else -0.5
            self.dirty = True
            self.dirty_subs = set(self.subs)
            self.trade_id += 1
            self.n_trade += 1
            self.broadcast({"ch": "trade", "id": self.trade_id, "ts": str(now_ns()), "px": round(self.mid, 1),
                            "sz": 0.01, "side": side})

    async def grid(self, period_ns: int, fn):
        while True:
            t = now_ns()
            nxt = (t // period_ns + 1) * period_ns
            await asyncio.sleep((nxt - t) / 1e9)
            # tight wait for the boundary
            while now_ns() < nxt:
                await asyncio.sleep(0)
            fn()

    async def sub_timer(self, sub):
        """Per-subscriber flush timer with a random phase (hidden per-connection batching)."""
        T = int(self.a.book_period_ms * 1e6)
        off = int(self.rng.random() * T)
        self.sub_phases_ms.append(off / 1e6)
        seq = 0
        while True:
            t = now_ns()
            nxt = ((t - off) // T + 1) * T + off
            await asyncio.sleep((nxt - t) / 1e9)
            if sub in self.dirty_subs:
                self.dirty_subs.discard(sub)
                seq += 1
                b, a = self.bbo()
                sub.send(wsframe.encode_server_frame(wsframe.OP_TEXT, json.dumps(
                    {"ch": "book", "seq": seq, "ts": str(now_ns()), "bids": b, "asks": a}, separators=(",", ":")).encode()))

    def flush_book(self):
        if self.a.per_conn_timer:
            return
        if self.dirty:
            self.dirty = False
            self.n_book += 1
            b, a = self.bbo()
            self.broadcast({"ch": "book", "seq": self.n_book, "ts": str(now_ns()), "bids": b, "asks": a})

    def heartbeat(self):
        self.broadcast({"ch": "heartbeat", "ts": str(now_ns())})

    async def main(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.a.cert, self.a.key)
        loop = asyncio.get_running_loop()
        srv = await loop.create_server(lambda: Sub(self), "127.0.0.1", self.a.port, ssl=ctx)
        stop = asyncio.Event()
        for sg in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sg, stop.set)
        tasks = [asyncio.create_task(x) for x in (
            self.book_changes(), self.trades(),
            self.grid(int(self.a.book_period_ms * 1e6), self.flush_book),
            self.grid(1_000_000_000, self.heartbeat))]
        await stop.wait()
        for t in tasks:
            t.cancel()
        srv.close()
        with open(self.a.truth, "w") as f:
            json.dump({"book_period_ms": self.a.book_period_ms, "book_anchor": "wall clock (t mod T == 0)",
                       "book_publish_only_if_changed": True,
                       "book_timer_scope": "per-connection (random phase per subscriber)" if self.a.per_conn_timer
                       else "shared (one timer for all subscribers)", "trade_rate_hz": self.a.trade_rate,
                       "book_change_rate_hz": self.a.book_change_rate, "heartbeat_period_ms": 1000.0,
                       "fanout_order": {"subscription": "subscription order (first subscriber served first)",
                                        "random": "random per message", "reverse": "reverse subscription order"}[self.a.fanout_order],
                       "fanout_gap_us": self.a.fanout_gap_us, "n_book": self.n_book, "n_trade": self.n_trade,
                       "seed": self.a.seed, "subscriptions": len(self.sub_log)}, f, indent=1)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18443)
    ap.add_argument("--cert", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--truth", required=True)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--book-period-ms", type=float, default=73.0)
    ap.add_argument("--trade-rate", type=float, default=4.0)
    ap.add_argument("--book-change-rate", type=float, default=25.0)
    ap.add_argument("--fanout-gap-us", type=float, default=40.0)
    ap.add_argument("--per-conn-timer", action="store_true")
    ap.add_argument("--fanout-order", choices=["subscription", "random", "reverse"], default="subscription")
    a = ap.parse_args(argv)
    asyncio.run(Exchange(a).main())


if __name__ == "__main__":
    main()
