"""Minimal sans-I/O RFC 6455 WebSocket client framing.

Written by hand (instead of using a library's protocol object) so that we control
exactly what is counted: bytes per socket read, frames per read and wire bytes per
message. No extensions (no permessage-deflate) and no subprotocols are offered.
"""
from __future__ import annotations

import base64
import hashlib
import os
import struct

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT, OP_TEXT, OP_BIN, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA


class HandshakeError(Exception):
    pass


class ProtocolError(Exception):
    pass


def make_key() -> bytes:
    return base64.b64encode(os.urandom(16))


def expected_accept(key: bytes) -> bytes:
    return base64.b64encode(hashlib.sha1(key + GUID).digest())


def build_handshake(host: str, path: str, key: bytes, user_agent: str = "exchange-latency-research/0.1") -> bytes:
    lines = [
        f"GET {path} HTTP/1.1",
        f"Host: {host}",
        "Upgrade: websocket",
        "Connection: Upgrade",
        f"Sec-WebSocket-Key: {key.decode()}",
        "Sec-WebSocket-Version: 13",
        f"User-Agent: {user_agent}",
        "",
        "",
    ]
    return "\r\n".join(lines).encode()


def encode_frame(opcode: int, payload: bytes, mask_key: bytes | None = None, fin: bool = True) -> bytes:
    """Client frames must be masked (RFC 6455 5.3)."""
    if mask_key is None:
        mask_key = os.urandom(4)
    b0 = (0x80 if fin else 0) | opcode
    n = len(payload)
    if n < 126:
        header = struct.pack("!BB", b0, 0x80 | n)
    elif n < 65536:
        header = struct.pack("!BBH", b0, 0x80 | 126, n)
    else:
        header = struct.pack("!BBQ", b0, 0x80 | 127, n)
    return header + mask_key + mask(payload, mask_key)


def mask(payload: bytes, key: bytes) -> bytes:
    if not payload:
        return b""
    n = len(payload)
    k = (key * (n // 4 + 1))[:n]
    return (int.from_bytes(payload, "big") ^ int.from_bytes(k, "big")).to_bytes(n, "big")


def encode_server_frame(opcode: int, payload: bytes, fin: bool = True) -> bytes:
    """Unmasked frame (server side); used by tests."""
    b0 = (0x80 if fin else 0) | opcode
    n = len(payload)
    if n < 126:
        header = struct.pack("!BB", b0, n)
    elif n < 65536:
        header = struct.pack("!BBH", b0, 126, n)
    else:
        header = struct.pack("!BBQ", b0, 127, n)
    return header + payload


class ClientParser:
    """Feed raw (decrypted) bytes; get handshake + frame events back.

    Events:
      ("open", status_line, headers_dict)
      ("msg", opcode, payload_bytes, wire_bytes)  -- complete (reassembled) data message
      ("ping", payload), ("pong", payload), ("close", code, reason)
    """

    def __init__(self, key: bytes):
        self.key = key
        self.open = False
        self.handshake_bytes = 0
        self._buf = bytearray()
        self._frag_op: int | None = None
        self._frag_parts: list[bytes] = []
        self._frag_wire = 0

    def feed(self, data: bytes) -> list[tuple]:
        self._buf += data
        events: list[tuple] = []
        if not self.open:
            idx = self._buf.find(b"\r\n\r\n")
            if idx < 0:
                if len(self._buf) > 65536:
                    raise HandshakeError("handshake response too large")
                return events
            head = bytes(self._buf[: idx + 4])
            del self._buf[: idx + 4]
            self.handshake_bytes = len(head)
            lines = head.decode("latin-1").split("\r\n")
            status = lines[0]
            headers = {}
            for ln in lines[1:]:
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            parts = status.split(" ", 2)
            if len(parts) < 2 or parts[1] != "101":
                raise HandshakeError(f"unexpected status: {status!r}")
            if headers.get("sec-websocket-accept", "").encode() != expected_accept(self.key):
                raise HandshakeError("bad Sec-WebSocket-Accept")
            self.open = True
            events.append(("open", status, headers))
        buf = self._buf
        pos = 0
        n = len(buf)
        while True:
            if n - pos < 2:
                break
            b0 = buf[pos]
            b1 = buf[pos + 1]
            fin = b0 & 0x80
            if b0 & 0x70:
                raise ProtocolError("RSV bits set but no extension negotiated")
            op = b0 & 0x0F
            masked = b1 & 0x80
            ln = b1 & 0x7F
            hl = 2
            if ln == 126:
                if n - pos < 4:
                    break
                ln = struct.unpack_from("!H", buf, pos + 2)[0]
                hl = 4
            elif ln == 127:
                if n - pos < 10:
                    break
                ln = struct.unpack_from("!Q", buf, pos + 2)[0]
                hl = 10
            if masked:
                hl += 4
            if n - pos < hl + ln:
                break
            payload = bytes(buf[pos + hl: pos + hl + ln])
            if masked:
                payload = mask(payload, bytes(buf[pos + hl - 4: pos + hl]))
            wire = hl + ln
            pos += wire
            if op >= 0x8:  # control frame
                if op == OP_PING:
                    events.append(("ping", payload))
                elif op == OP_PONG:
                    events.append(("pong", payload))
                elif op == OP_CLOSE:
                    code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else 1005
                    events.append(("close", code, payload[2:].decode("utf-8", "replace")))
                continue
            if op == OP_CONT:
                if self._frag_op is None:
                    raise ProtocolError("continuation without start")
                self._frag_parts.append(payload)
                self._frag_wire += wire
                if fin:
                    events.append(("msg", self._frag_op, b"".join(self._frag_parts), self._frag_wire))
                    self._frag_op, self._frag_parts, self._frag_wire = None, [], 0
            else:
                if fin:
                    events.append(("msg", op, payload, wire))
                else:
                    self._frag_op, self._frag_parts, self._frag_wire = op, [payload], wire
        if pos:
            del buf[:pos]
        return events
