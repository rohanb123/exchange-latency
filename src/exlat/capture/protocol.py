"""asyncio.Protocol that timestamps every socket read before doing anything else."""
from __future__ import annotations

import asyncio
import socket
import time
from typing import Callable

from .. import wsframe

_CLK_REAL = time.CLOCK_REALTIME
_CLK_MONO = getattr(time, "CLOCK_MONOTONIC_RAW", time.CLOCK_MONOTONIC)
_gettime = time.clock_gettime_ns


class FeedProtocol(asyncio.Protocol):
    def __init__(self, conn_id: str, host: str, path: str, put: Callable, on_open: Callable[["FeedProtocol"], None]):
        self.conn_id = conn_id
        self.host = host
        self.path = path
        self.put = put
        self.on_open_cb = on_open
        self.key = wsframe.make_key()
        self.parser = wsframe.ClientParser(self.key)
        self.transport: asyncio.Transport | None = None
        self.read_id = 0
        self.last_read_mono = 0
        self.closed = asyncio.get_event_loop().create_future()
        self.close_reason = ""
        self.opened = False

    # ------------------------------------------------------------------
    def connection_made(self, transport):
        self.transport = transport
        sock = transport.get_extra_info("socket")
        if sock is not None:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            except OSError:
                pass
        transport.write(wsframe.build_handshake(self.host, self.path, self.key))

    def data_received(self, data: bytes):
        tr = _gettime(_CLK_REAL)          # FIRST: stamp the read
        tm = _gettime(_CLK_MONO)
        self.read_id += 1
        rid = self.read_id
        self.last_read_mono = tm
        try:
            events = self.parser.feed(data)
        except (wsframe.HandshakeError, wsframe.ProtocolError) as e:
            self.put(("read", self.conn_id, rid, tr, tm, len(data), 0))
            self._finish(f"protocol_error:{e}")
            return
        nm = 0
        put = self.put
        cid = self.conn_id
        msgs = []
        for ev in events:
            t = ev[0]
            if t == "msg":
                msgs.append(ev)
            elif t == "ping":
                self.transport.write(wsframe.encode_frame(wsframe.OP_PONG, ev[1]))
            elif t == "close":
                self.close_reason = f"server_close:{ev[1]}:{ev[2]}"
                try:
                    self.transport.write(wsframe.encode_frame(wsframe.OP_CLOSE, ev[1].to_bytes(2, "big") if ev[1] != 1005 else b""))
                except Exception:
                    pass
            elif t == "open":
                self.opened = True
        put(("read", cid, rid, tr, tm, len(data), len(msgs)))
        for i, ev in enumerate(msgs):
            put(("msg", cid, rid, i, tr, tm, ev[1], ev[3], ev[2]))
        if self.opened and events and events[0][0] == "open":
            self.on_open_cb(self)
        if self.close_reason:
            self.transport.close()

    def send_text(self, s: str) -> int:
        """Send a text frame; returns the CLOCK_REALTIME ns just before write."""
        frame = wsframe.encode_frame(wsframe.OP_TEXT, s.encode())
        t1 = _gettime(_CLK_REAL)
        self.transport.write(frame)
        return t1

    def close(self, code: int = 1000):
        if self.transport and not self.transport.is_closing():
            try:
                self.transport.write(wsframe.encode_frame(wsframe.OP_CLOSE, code.to_bytes(2, "big")))
            except Exception:
                pass
            self.transport.close()

    def connection_lost(self, exc):
        self._finish(self.close_reason or (f"conn_lost:{exc!r}" if exc else "conn_lost"))

    def _finish(self, reason: str):
        if not self.close_reason:
            self.close_reason = reason
        if self.transport and not self.transport.is_closing():
            self.transport.close()
        if not self.closed.done():
            self.closed.set_result(self.close_reason)
