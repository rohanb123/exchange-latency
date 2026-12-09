"""Streaming TCP reassembly (inbound direction) feeding a TLS record-header parser.

Only record headers are inspected (5 bytes), so memory stays bounded for multi-GB captures.
Each record gets: type, length, t_first (arrival of its first header byte), t_last (time its
last byte became available in order, i.e. max over arrival times up to that byte), n_segments.
"""
from __future__ import annotations

MOD = 1 << 32


class TlsRecordParser:
    def __init__(self):
        self.records: list[tuple] = []  # (rtype, rlen, t_first, t_last, nseg)
        self._hdr = bytearray()
        self._t_first = 0
        self._remaining = 0
        self._rtype = 0
        self._rlen = 0
        self._nseg = 0
        self.bad = False

    def feed(self, ts: int, data: bytes):
        i, n = 0, len(data)
        seg_counted = False
        while i < n and not self.bad:
            if self._remaining == 0:
                if not self._hdr:
                    self._t_first = ts
                    self._nseg = 0
                    seg_counted = False
                take = min(5 - len(self._hdr), n - i)
                self._hdr += data[i:i + take]
                i += take
                if not seg_counted:
                    self._nseg += 1
                    seg_counted = True
                if len(self._hdr) == 5:
                    self._rtype = self._hdr[0]
                    if self._rtype not in (0x14, 0x15, 0x16, 0x17) or self._hdr[1] != 0x03:
                        self.bad = True  # lost sync (should not happen with complete capture)
                        return
                    self._rlen = (self._hdr[3] << 8) | self._hdr[4]
                    self._remaining = self._rlen
                    self._hdr = bytearray()
                    if self._remaining == 0:
                        self.records.append((self._rtype, 0, self._t_first, ts, self._nseg))
            else:
                if not seg_counted:
                    self._nseg += 1
                    seg_counted = True
                take = min(self._remaining, n - i)
                i += take
                self._remaining -= take
                if self._remaining == 0:
                    self.records.append((self._rtype, self._rlen, self._t_first, ts, self._nseg))
                    seg_counted = False


class InboundStream:
    """In-order delivery of one TCP direction with retransmit/out-of-order handling."""

    def __init__(self, isn: int):
        self.base = (isn + 1) % MOD
        self.expected = 0  # relative offset
        self.pending: dict[int, tuple[int, bytes]] = {}
        self.avail_ts = 0
        self.tls = TlsRecordParser()
        self.retransmit_bytes = 0
        self.ooo_segments = 0

    def _rel(self, seq: int) -> int:
        """32-bit sequence -> 64-bit stream offset, choosing the unwrap closest to `expected`."""
        r = (seq - self.base) % MOD
        hi = (self.expected // MOD) * MOD
        return min((hi - MOD + r, hi + r, hi + MOD + r), key=lambda c: abs(c - self.expected))

    def add(self, ts: int, seq: int, payload: bytes):
        if not payload:
            return
        off = self._rel(seq)
        end = off + len(payload)
        if end <= self.expected:
            self.retransmit_bytes += len(payload)
            return
        if off > self.expected:
            self.ooo_segments += 1
            prev = self.pending.get(off)
            if prev is None or len(prev[1]) < len(payload):
                self.pending[off] = (ts if prev is None else min(ts, prev[0]), payload)
            return
        self._deliver(ts, payload[self.expected - off:])
        while self.pending:
            nxt = [k for k in self.pending if k <= self.expected]
            if not nxt:
                break
            for k in sorted(nxt):
                t2, p2 = self.pending.pop(k)
                if k + len(p2) > self.expected:
                    self._deliver(t2, p2[self.expected - k:])
                else:
                    self.retransmit_bytes += len(p2)

    def _deliver(self, ts: int, data: bytes):
        self.avail_ts = max(self.avail_ts, ts)
        self.expected += len(data)
        self.tls.feed(self.avail_ts, data)
