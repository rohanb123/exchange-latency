"""Writer thread: drains a bounded queue into rotating gzip JSONL files.

The event loop only ever calls `put()` (non-blocking). JSON encoding, payload
decoding and disk I/O happen here, off the hot path.
"""
from __future__ import annotations

import gzip
import json
import os
import queue
import threading
import time

from ..timeutil import now_mono_ns, now_real_ns

# Tuple layouts placed on the queue by the capture process (first field = kind):
#   ("read", conn, read_id, tr, tm, nbytes, nmsgs)
#   ("msg",  conn, read_id, idx, tr, tm, opcode, wire_bytes, payload_bytes)
#   anything else: ("rec", dict)


class Writer:
    def __init__(self, out_dir: str, venue: str, rotate_s: float = 1800.0, maxsize: int = 2_000_000):
        self.out_dir = out_dir
        self.venue = venue
        self.rotate_s = rotate_s
        self.q: queue.Queue = queue.Queue(maxsize=maxsize)
        self.dropped = 0
        self.written = 0
        self._stop = threading.Event()
        self._file_idx = -1
        self._fh = None
        self._opened_at = 0.0
        self._thread = threading.Thread(target=self._run, name=f"writer-{venue}", daemon=True)

    # --- hot path -----------------------------------------------------------
    def put(self, item) -> None:
        try:
            self.q.put_nowait(item)
        except queue.Full:
            self.dropped += 1

    def rec(self, d: dict) -> None:
        self.put(("rec", d))

    # --- thread -------------------------------------------------------------
    def start(self) -> None:
        os.makedirs(self.out_dir, exist_ok=True)
        self._rotate()
        self._thread.start()

    def _rotate(self) -> None:
        if self._fh:
            self._fh.close()
        self._file_idx += 1
        path = os.path.join(self.out_dir, f"{self.venue}-{self._file_idx:03d}.jsonl.gz")
        self._fh = gzip.open(path, "wt", compresslevel=3, encoding="utf-8")
        self._opened_at = time.monotonic()

    @staticmethod
    def _encode(item) -> str:
        kind = item[0]
        if kind == "msg":
            _, c, r, i, tr, tm, op, wb, payload = item
            p = payload.decode("utf-8", "replace") if op == 1 else payload.hex()
            return json.dumps({"k": "msg", "c": c, "r": r, "i": i, "tr": tr, "tm": tm, "op": op, "wb": wb, "p": p},
                              separators=(",", ":"))
        if kind == "read":
            _, c, r, tr, tm, n, nm = item
            return json.dumps({"k": "read", "c": c, "r": r, "tr": tr, "tm": tm, "n": n, "nm": nm},
                              separators=(",", ":"))
        return json.dumps(item[1], separators=(",", ":"))

    def _run(self) -> None:
        last_flush = time.monotonic()
        last_drop_report = time.monotonic()
        while True:
            try:
                item = self.q.get(timeout=0.2)
            except queue.Empty:
                item = None
            if item is not None:
                self._fh.write(self._encode(item))
                self._fh.write("\n")
                self.written += 1
            now = time.monotonic()
            if now - last_drop_report >= 10.0:
                self._fh.write(json.dumps({"k": "drop", "tr": now_real_ns(), "tm": now_mono_ns(), "n": self.dropped}) + "\n")
                last_drop_report = now
            if now - last_flush >= 1.0:
                self._fh.flush()
                last_flush = now
            if now - self._opened_at >= self.rotate_s:
                self._rotate()
            if item is None and self._stop.is_set() and self.q.empty():
                break
        self._fh.write(json.dumps({"k": "drop", "tr": now_real_ns(), "tm": now_mono_ns(), "n": self.dropped, "final": True}) + "\n")
        self._fh.close()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=60)
