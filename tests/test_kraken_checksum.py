from decimal import Decimal as D

from exlat.normalize.book import L2Book
from exlat.normalize.kraken_checksum import checksum

BIDS = [("45283.5", "0.10000000"), ("45283.4", "1.54582015"), ("45282.1", "0.10000000"), ("45281.0", "0.10000000"),
        ("45280.3", "1.54592586"), ("45279.0", "0.07990000"), ("45277.6", "0.03310103"), ("45277.5", "0.30000000"),
        ("45277.3", "1.54602737"), ("45276.6", "0.15445238")]
ASKS = [("45285.2", "0.00100000"), ("45286.4", "1.54571953"), ("45286.6", "1.54571109"), ("45289.6", "1.54560911"),
        ("45290.2", "0.15890660"), ("45291.8", "1.54553491"), ("45294.7", "0.04454749"), ("45296.1", "0.35380000"),
        ("45297.5", "0.09945542"), ("45299.5", "0.18772827")]


def _d(levels):
    return [(D(p), D(q)) for p, q in levels]


def test_documented_vector():
    assert checksum(_d(BIDS), _d(ASKS)) == 3310070434


def test_trailing_zeros_survive_float_like_input():
    # JSON may drop trailing zeros ("0.1"); fixed-precision formatting must restore them
    bids = [(D(p), D(q).normalize()) for p, q in BIDS]
    asks = [(D(p), D(q).normalize()) for p, q in ASKS]
    assert checksum(bids, asks) == 3310070434


def test_checksum_through_book():
    b = L2Book()
    b.apply_snapshot(_d(BIDS), _d(ASKS))
    bids, asks = b.top(10)
    assert checksum(bids, asks) == 3310070434
    b.apply_delta("bid", D("45283.5"), D("0"))
    bids, asks = b.top(10)
    assert checksum(bids, asks) != 3310070434


def test_book_basic():
    b = L2Book()
    b.apply_snapshot([(100.0, 1.0), (99.0, 2.0)], [(101.0, 1.0), (102.0, 3.0)])
    assert b.best_bid() == (100.0, 1.0) and b.best_ask() == (101.0, 1.0)
    b.apply_delta("ask", 101.0, 0)
    assert b.best_ask() == (102.0, 3.0)
    b.apply_delta("bid", 100.5, 4.0)
    assert b.best_bid() == (100.5, 4.0)
    b.apply_delta("bid", 102.0, 1.0)
    assert b.check_crossed() and b.crossed == 1
    for i in range(20):
        b.apply_delta("ask", 200.0 + i, 1.0)
    b.truncate(10)
    assert len(b.asks) == 10 and b.best_ask() == (102.0, 3.0)
