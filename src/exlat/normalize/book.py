"""Price-level order book (L2) with snapshot/delta application."""
from __future__ import annotations

from sortedcontainers import SortedDict


class L2Book:
    def __init__(self):
        self.bids = SortedDict()  # price -> size
        self.asks = SortedDict()
        self.crossed = 0

    def clear(self):
        self.bids.clear()
        self.asks.clear()

    def apply_snapshot(self, bids, asks):
        self.clear()
        for p, s in bids:
            if s:
                self.bids[p] = s
        for p, s in asks:
            if s:
                self.asks[p] = s

    def apply_delta(self, side: str, price, size):
        book = self.bids if side == "bid" else self.asks
        if size == 0:
            book.pop(price, None)
        else:
            book[price] = size

    def truncate(self, depth: int):
        while len(self.bids) > depth:
            self.bids.popitem(0)
        while len(self.asks) > depth:
            self.asks.popitem(-1)

    def best_bid(self):
        return self.bids.peekitem(-1) if self.bids else (None, None)

    def best_ask(self):
        return self.asks.peekitem(0) if self.asks else (None, None)

    def top(self, n: int):
        bids = [self.bids.peekitem(-1 - i) for i in range(min(n, len(self.bids)))]
        asks = [self.asks.peekitem(i) for i in range(min(n, len(self.asks)))]
        return bids, asks

    def check_crossed(self) -> bool:
        bb, _ = self.best_bid()
        ba, _ = self.best_ask()
        if bb is not None and ba is not None and bb >= ba:
            self.crossed += 1
            return True
        return False
