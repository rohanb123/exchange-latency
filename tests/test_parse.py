import calendar

from exlat.normalize.parse import ConnNormalizer
from exlat.timeutil import epoch_seconds_str_to_ns, rfc3339_to_ns


def _out():
    return {"msgs": [], "trades": [], "bbo": []}


def _rec(p, r=1, i=0, tr=1_796_768_694_123_456_789):
    return {"p": p, "r": r, "i": i, "tr": tr, "tm": 5, "wb": len(p) + 2}


def test_rfc3339_exact():
    assert rfc3339_to_ns("2026-12-08T22:24:54.009753Z") == calendar.timegm((2026, 12, 8, 22, 24, 54)) * 10**9 + 9_753_000
    assert rfc3339_to_ns("2026-12-08T22:24:54Z") % 10**9 == 0
    assert rfc3339_to_ns("2026-12-08T22:24:54.123456789Z") % 10**9 == 123456789
    assert isinstance(rfc3339_to_ns("2026-12-08T22:24:54.1+00:00"), int)
    assert epoch_seconds_str_to_ns("1796768720.582") == 1796768720582000000


def test_coinbase_book_and_match():
    out = _out()
    n = ConnNormalizer("coinbase", "cb-0001", out)
    n.process(_rec('{"type":"snapshot","product_id":"BTC-USD","bids":[["100.00","1.5"],["99.00","2"]],"asks":[["101.00","1"]]}'))
    n.process(_rec('{"type":"l2update","product_id":"BTC-USD","changes":[["buy","100.50","0.3"],["sell","101.00","0"],["sell","102.00","4"]],"time":"2026-12-08T22:24:54.009753Z"}'))
    n.process(_rec('{"type":"match","trade_id":10,"sequence":50,"maker_order_id":"a","taker_order_id":"b","time":"2026-12-08T22:24:54.010000Z","product_id":"BTC-USD","size":"0.1","price":"100.5","side":"sell"}'))
    n.process(_rec('{"type":"heartbeat","last_trade_id":10,"product_id":"BTC-USD","sequence":51,"time":"2026-12-08T22:24:55.000000Z"}'))
    m = out["msgs"]
    assert [x["channel"] for x in m] == ["book_snapshot", "book", "trade", "heartbeat"]
    assert m[1]["exch_sem"] == "last_event_in_batch" and m[1]["n_items"] == 3
    assert out["bbo"][-1]["bid_px"] == 100.5 and out["bbo"][-1]["ask_px"] == 102.0
    t = out["trades"][0]
    assert t["side"] == "buy"  # maker sold -> taker bought (up-tick)
    assert t["trade_id"] == 10 and isinstance(t["exch_ts_ns"], int)
    assert m[3]["trade_id_last"] == 10


def test_kraken_book_checksum_and_trades():
    from decimal import Decimal as D
    from exlat.normalize.kraken_checksum import checksum
    out = _out()
    n = ConnNormalizer("kraken", "kr-0001", out)
    bids = [(D("100.0"), D("1.00000000")), (D("99.5"), D("2.00000000"))]
    asks = [(D("100.5"), D("0.50000000"))]
    cs = checksum(bids, asks)
    n.process(_rec('{"channel":"book","type":"snapshot","data":[{"symbol":"BTC/USD","bids":[{"price":100.0,"qty":1.0},{"price":99.5,"qty":2.0}],"asks":[{"price":100.5,"qty":0.5}],"checksum":%d,"timestamp":"2026-12-08T22:24:54.000001Z"}]}' % cs))
    asks2 = [(D("100.5"), D("0.50000000")), (D("101.0"), D("3.00000000"))]
    cs2 = checksum([(D("99.5"), D("2.00000000"))], asks2)
    n.process(_rec('{"channel":"book","type":"update","data":[{"symbol":"BTC/USD","bids":[{"price":100.0,"qty":0}],"asks":[{"price":101.0,"qty":3.0}],"checksum":%d,"timestamp":"2026-12-08T22:24:54.000002Z"}]}' % cs2))
    n.process(_rec('{"channel":"trade","type":"update","data":[{"symbol":"BTC/USD","side":"buy","price":100.5,"qty":0.1,"ord_type":"market","trade_id":7,"timestamp":"2026-12-08T22:24:54.000003Z"},{"symbol":"BTC/USD","side":"buy","price":100.5,"qty":0.2,"ord_type":"market","trade_id":8,"timestamp":"2026-12-08T22:24:54.000003Z"}]}'))
    n.process(_rec('{"method":"pong","req_id":3,"time_in":"2026-12-08T22:26:31.252936Z","time_out":"2026-12-08T22:26:31.252959Z"}'))
    n.process(_rec('{"channel":"heartbeat"}'))
    n.process(_rec('{"weird":1}'))
    assert n.checksum_ok == 2 and n.checksum_bad == 0
    assert len(out["trades"]) == 2 and out["msgs"][2]["n_items"] == 2
    assert out["msgs"][2]["trade_id_first"] == 7 and out["msgs"][2]["trade_id_last"] == 8
    assert out["msgs"][3]["channel"] == "pong" and out["msgs"][3]["srv_out_ns"] - out["msgs"][3]["srv_in_ns"] == 23_000
    assert out["msgs"][4]["channel"] == "heartbeat" and out["msgs"][5]["channel"] == "other"
    assert out["bbo"][-1]["bid_px"] == 99.5


def test_bitstamp():
    out = _out()
    n = ConnNormalizer("bitstamp", "bs-0001", out)
    n.process(_rec('{"data":{"id":42,"timestamp":"1796768694","amount":0.01,"amount_str":"0.01000000","price":100,"price_str":"100","type":1,"microtimestamp":"1796768694123000","buy_order_id":1,"sell_order_id":2},"channel":"live_trades_btcusd","event":"trade"}'))
    n.process(_rec('{"data":{"timestamp":"1796768694","microtimestamp":"1796768694100123","bids":[["99","1"]],"asks":[["101","2"]]},"channel":"order_book_btcusd","event":"data"}'))
    m = out["msgs"]
    assert m[0]["exch_ts_ns"] == 1796768694123000000 and out["trades"][0]["side"] == "sell"
    assert m[1]["exch_sem"] == "publish" and out["bbo"][0]["mid"] == 100.0
    assert all(isinstance(x["recv_real_ns"], int) for x in m)


def test_payload_key_identity():
    from exlat.normalize.parse import payload_key
    assert payload_key('{"a":1}') == payload_key('{"a":1}') != payload_key('{"a":2}')
