"""Kraken WS v2 book checksum (CRC32 over top-10 asks then bids)."""
from __future__ import annotations

import zlib
from decimal import Decimal

# BTC/USD instrument precision (from the instrument channel): price 1 dp, qty 8 dp.
PRICE_DP = 1
QTY_DP = 8


def _fmt(v: Decimal, dp: int) -> str:
    s = format(v.quantize(Decimal(1).scaleb(-dp)), "f").replace(".", "").lstrip("0")
    return s


def checksum(bids, asks, price_dp: int = PRICE_DP, qty_dp: int = QTY_DP) -> int:
    """bids: best-first (descending), asks: best-first (ascending); lists of (Decimal price, Decimal qty)."""
    parts = []
    for p, q in asks[:10]:
        parts.append(_fmt(p, price_dp) + _fmt(q, qty_dp))
    for p, q in bids[:10]:
        parts.append(_fmt(p, price_dp) + _fmt(q, qty_dp))
    return zlib.crc32("".join(parts).encode()) & 0xFFFFFFFF
