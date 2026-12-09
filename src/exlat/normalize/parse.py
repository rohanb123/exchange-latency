"""Per-connection streaming normalizer: raw payload -> msgs / trades / bbo rows.

Exchange timestamp semantics recorded per message (exch_sem):
  event                 matching-engine event time (Coinbase match/ticker, Kraken trade/book, Bitstamp trade)
  last_event_in_batch   Coinbase level2_batch l2update.time (documented)
  publish               Coinbase heartbeat, Bitstamp order_book / diff_order_book (hypothesis, tested in H1)
  none                  no timestamp
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from ..timeutil import micros_str_to_ns, rfc3339_to_ns
from .book import L2Book
from .kraken_checksum import checksum as kraken_crc

try:
    import orjson

    _loads = orjson.loads
except ImportError:  # pragma: no cover
    _loads = json.loads

KRAKEN_DEPTH = 10


def payload_key(p: str) -> int:
    """64-bit signed hash of the exact payload text (cross-connection message identity)."""
    return int.from_bytes(hashlib.blake2b(p.encode(), digest_size=8).digest(), "little", signed=True)


class ConnNormalizer:
    def __init__(self, venue: str, conn_id: str, out: dict):
        self.venue = venue
        self.conn_id = conn_id
        self.out = out
        self.book = L2Book()
        self.have_book = False
        self.msg_id = 0
        self.last_bbo = None
        self.checksum_ok = 0
        self.checksum_bad = 0

    # ------------------------------------------------------------------
    def process(self, rec: dict):
        p = rec["p"]
        try:
            m = _loads(p)
        except Exception:  # noqa: BLE001
            m = None
        row = {
            "venue": self.venue, "conn_id": self.conn_id, "msg_id": self.msg_id, "read_id": rec["r"],
            "idx_in_read": rec["i"], "recv_real_ns": rec["tr"], "recv_mono_ns": rec["tm"], "wire_bytes": rec["wb"],
            "channel": "other", "kind": "", "exch_ts_ns": None, "exch_sem": "none", "seq": None, "n_items": 0,
            "key": payload_key(p), "trade_id_first": None, "trade_id_last": None, "req_id": None,
            "srv_in_ns": None, "srv_out_ns": None,
        }
        self.msg_id += 1
        if isinstance(m, dict):
            getattr(self, "_" + self.venue)(m, row, p)
        self.out["msgs"].append(row)

    # ------------------------------------------------------------------
    def _trade(self, row, exch_ts, price, size, side, trade_id):
        self.out["trades"].append({
            "venue": self.venue, "conn_id": self.conn_id, "msg_id": row["msg_id"], "recv_real_ns": row["recv_real_ns"],
            "recv_mono_ns": row["recv_mono_ns"], "exch_ts_ns": exch_ts, "price": float(price), "size": float(size),
            "side": side, "trade_id": trade_id,
        })

    def _emit_bbo(self, row, checksum_ok=None):
        bb, bbs = self.book.best_bid()
        ba, bas = self.book.best_ask()
        if bb is None or ba is None:
            return
        cur = (float(bb), float(bbs), float(ba), float(bas))
        if cur == self.last_bbo and checksum_ok is not False:
            return
        self.last_bbo = cur
        self.out["bbo"].append({
            "venue": self.venue, "conn_id": self.conn_id, "msg_id": row["msg_id"], "recv_real_ns": row["recv_real_ns"],
            "recv_mono_ns": row["recv_mono_ns"], "exch_ts_ns": row["exch_ts_ns"], "bid_px": cur[0], "bid_sz": cur[1],
            "ask_px": cur[2], "ask_sz": cur[3], "mid": (cur[0] + cur[2]) / 2, "spread": cur[2] - cur[0],
            "checksum_ok": checksum_ok,
        })

    # ---------------------------------------------------------------- Coinbase
    def _coinbase(self, m, row, p):
        t = m.get("type", "")
        row["kind"] = t
        ts = m.get("time")
        if t == "l2update":
            row["channel"] = "book"
            row["exch_ts_ns"] = rfc3339_to_ns(ts) if ts else None
            row["exch_sem"] = "last_event_in_batch"
            ch = m.get("changes", [])
            row["n_items"] = len(ch)
            if self.have_book:
                for side, px, sz in ch:
                    self.book.apply_delta("bid" if side == "buy" else "ask", float(px), float(sz))
                self.book.check_crossed()
                self._emit_bbo(row)
        elif t == "snapshot":
            row["channel"] = "book_snapshot"
            self.book.apply_snapshot([(float(a), float(b)) for a, b in m.get("bids", [])],
                                     [(float(a), float(b)) for a, b in m.get("asks", [])])
            self.have_book = True
            row["n_items"] = len(m.get("bids", [])) + len(m.get("asks", []))
            self._emit_bbo(row)
        elif t in ("match", "last_match"):
            row["channel"] = "trade"
            row["exch_ts_ns"] = rfc3339_to_ns(ts)
            row["exch_sem"] = "event"
            row["seq"] = m.get("sequence")
            tid = m.get("trade_id")
            row["trade_id_first"] = row["trade_id_last"] = tid
            row["n_items"] = 1
            if t == "match":
                # Coinbase 'side' is the MAKER side; taker side is the opposite
                taker = "buy" if m.get("side") == "sell" else "sell"
                self._trade(row, row["exch_ts_ns"], m["price"], m["size"], taker, tid)
        elif t == "ticker":
            row["channel"] = "ticker"
            row["exch_ts_ns"] = rfc3339_to_ns(ts) if ts else None
            row["exch_sem"] = "event"
            row["seq"] = m.get("sequence")
            row["trade_id_first"] = row["trade_id_last"] = m.get("trade_id")
            row["n_items"] = 1
        elif t == "heartbeat":
            row["channel"] = "heartbeat"
            row["exch_ts_ns"] = rfc3339_to_ns(ts) if ts else None
            row["exch_sem"] = "publish"
            row["seq"] = m.get("sequence")
            row["trade_id_last"] = m.get("last_trade_id")
        else:
            row["channel"] = "control"

    # ---------------------------------------------------------------- Kraken
    def _kraken(self, m, row, p):
        ch = m.get("channel")
        if ch is None:
            meth = m.get("method", "")
            row["kind"] = meth
            row["channel"] = "control" if meth else "other"
            if meth == "pong":
                row["channel"] = "pong"
                row["req_id"] = m.get("req_id")
                if m.get("time_in"):
                    row["srv_in_ns"] = rfc3339_to_ns(m["time_in"])
                    row["srv_out_ns"] = rfc3339_to_ns(m["time_out"])
            return
        t = m.get("type", "")
        row["kind"] = f"{ch}:{t}"
        if ch == "book":
            dm = json.loads(p, parse_float=Decimal, parse_int=Decimal)
            d = dm["data"][0]
            ts = d.get("timestamp")
            row["exch_ts_ns"] = rfc3339_to_ns(ts) if ts else None
            row["exch_sem"] = "event" if ts else "none"
            bids = [(x["price"], x["qty"]) for x in d.get("bids", [])]
            asks = [(x["price"], x["qty"]) for x in d.get("asks", [])]
            row["n_items"] = len(bids) + len(asks)
            if t == "snapshot":
                row["channel"] = "book_snapshot"
                self.book.apply_snapshot(bids, asks)
                self.have_book = True
            else:
                row["channel"] = "book"
                if not self.have_book:
                    return
                for px, q in bids:
                    self.book.apply_delta("bid", px, q)
                for px, q in asks:
                    self.book.apply_delta("ask", px, q)
                self.book.truncate(KRAKEN_DEPTH)
            ok = None
            if "checksum" in d:
                tb, ta = self.book.top(10)
                ok = kraken_crc(tb, ta) == int(d["checksum"])
                if ok:
                    self.checksum_ok += 1
                else:
                    self.checksum_bad += 1
            self.book.check_crossed()
            self._emit_bbo(row, ok)
        elif ch == "trade":
            row["channel"] = "trade"
            items = m.get("data", [])
            row["n_items"] = len(items)
            if items:
                row["exch_ts_ns"] = rfc3339_to_ns(items[-1]["timestamp"])
                row["exch_sem"] = "event"
                row["trade_id_first"] = items[0].get("trade_id")
                row["trade_id_last"] = items[-1].get("trade_id")
            for it in items:
                self._trade(row, rfc3339_to_ns(it["timestamp"]), it["price"], it["qty"], it["side"], it.get("trade_id"))
        elif ch == "ticker":
            row["channel"] = "ticker"
            d = (m.get("data") or [{}])[0]
            if d.get("timestamp"):
                row["exch_ts_ns"] = rfc3339_to_ns(d["timestamp"])
                row["exch_sem"] = "event"
            row["n_items"] = 1
        elif ch == "heartbeat":
            row["channel"] = "heartbeat"
        elif ch == "status":
            row["channel"] = "status"
        else:
            row["channel"] = "control"

    # ---------------------------------------------------------------- Bitstamp
    def _bitstamp(self, m, row, p):
        ev = m.get("event", "")
        chn = m.get("channel", "")
        row["kind"] = f"{chn}:{ev}"
        d = m.get("data") or {}
        if ev == "trade" and chn.startswith("live_trades"):
            row["channel"] = "trade"
            row["exch_ts_ns"] = micros_str_to_ns(d["microtimestamp"])
            row["exch_sem"] = "event"
            row["trade_id_first"] = row["trade_id_last"] = d.get("id")
            row["n_items"] = 1
            side = "buy" if d.get("type") == 0 else "sell"
            self._trade(row, row["exch_ts_ns"], d.get("price_str", d.get("price")), d.get("amount_str", d.get("amount")),
                        side, d.get("id"))
        elif ev == "data" and chn.startswith("order_book"):
            row["channel"] = "book_snapshot_periodic"
            row["exch_ts_ns"] = micros_str_to_ns(d["microtimestamp"])
            row["exch_sem"] = "publish"
            bids = [(float(a), float(b)) for a, b in d.get("bids", [])]
            asks = [(float(a), float(b)) for a, b in d.get("asks", [])]
            row["n_items"] = len(bids) + len(asks)
            self.book.apply_snapshot(bids, asks)
            self.have_book = True
            self._emit_bbo(row)
        elif ev == "data" and chn.startswith("diff_order_book"):
            row["channel"] = "book_diff"
            row["exch_ts_ns"] = micros_str_to_ns(d["microtimestamp"])
            row["exch_sem"] = "publish"
            row["n_items"] = len(d.get("bids", [])) + len(d.get("asks", []))
        elif ev == "bts:request_reconnect":
            row["channel"] = "status"
        else:
            row["channel"] = "control"

    # ---------------------------------------------------------------- simulator
    def _sim(self, m, row, p):
        ch = m.get("ch", "")
        row["kind"] = ch
        ts = m.get("ts")
        if ts is not None:
            row["exch_ts_ns"] = int(ts)
        if ch == "book":
            row["channel"] = "book"
            row["exch_sem"] = "publish"
            row["seq"] = m.get("seq")
            self.book.apply_snapshot([tuple(x) for x in m["bids"]], [tuple(x) for x in m["asks"]])
            self.have_book = True
            row["n_items"] = 2
            self._emit_bbo(row)
        elif ch == "trade":
            row["channel"] = "trade"
            row["exch_sem"] = "event"
            row["trade_id_first"] = row["trade_id_last"] = m.get("id")
            row["n_items"] = 1
            self._trade(row, row["exch_ts_ns"], m["px"], m["sz"], m["side"], m.get("id"))
        elif ch == "heartbeat":
            row["channel"] = "heartbeat"
            row["exch_sem"] = "publish"
        else:
            row["channel"] = "control"
