"""H5: feed integrity -- trade-id gaps, checksum failures, cross-connection completeness, reconnects."""
from __future__ import annotations

import json
import os

import numpy as np
import pandas as pd

from .stats import clopper_pearson


def id_gaps(ids: np.ndarray):
    ids = np.asarray(ids, dtype=np.int64)
    d = np.diff(ids)
    return {"n": int(len(ids)), "gaps": int(np.sum(d > 1)), "missing": int(np.sum(d[d > 1] - 1)),
            "dups": int(np.sum(d == 0)), "reorders": int(np.sum(d < 0))}


def run(R, P):
    out = {"venues": {}}
    norm = {}
    ns = os.path.join(R.pq, "normalize_stats.json")
    if os.path.exists(ns):
        norm = json.load(open(ns))
    for venue in ("coinbase", "kraken", "bitstamp", "sim"):
        m = R.msgs(venue, columns=["venue", "conn_id", "msg_id", "read_id", "recv_real_ns", "channel", "kind",
                                    "trade_id_first", "trade_id_last", "key"])
        if not len(m):
            continue
        v = {}
        if venue in ("coinbase", "kraken"):
            tot = {"n": 0, "gaps": 0, "missing": 0, "dups": 0, "reorders": 0}
            t = m[(m.channel == "trade") & (m.kind != "last_match")]
            for cid, g in t.groupby("conn_id"):
                ids = []
                for a, b in zip(g.trade_id_first, g.trade_id_last):
                    if pd.notna(a):
                        ids.extend(range(int(a), int(b) + 1))
                r = id_gaps(np.array(ids))
                for k in tot:
                    tot[k] += r[k]
            tot["gap_rate_ci95"] = clopper_pearson(tot["gaps"], max(tot["n"], 1))
            tot["rule_of_three_upper"] = 3 / tot["n"] if tot["n"] and tot["gaps"] == 0 else None
            v["trade_id_continuity"] = tot
        if venue == "coinbase":
            hb = m[m.channel == "heartbeat"]
            bad = 0
            for cid, g in m[m.channel.isin(["trade", "heartbeat"])].sort_values("msg_id").groupby("conn_id"):
                seen = -1
                for ch, tid in zip(g.channel, g.trade_id_last):
                    if pd.isna(tid):
                        continue
                    if ch == "trade":
                        seen = max(seen, int(tid))
                    elif seen >= 0 and int(tid) > seen + 1:
                        bad += 1
            v["heartbeat_ahead_of_matches"] = {"n_heartbeats": int(len(hb)), "violations": bad}
        if venue == "kraken":
            v["book_checksum"] = {"ok": norm.get("checksum_ok"), "bad": norm.get("checksum_bad")}
        # cross-connection completeness: messages present on some but not all concurrent conns
        conns = R.conns
        cb = conns[(conns.venue == venue)]
        per_ch = {}
        for b, cc in cb[cb["rank"] >= 0].groupby("block"):
            ids = cc.conn_id.tolist()
            mm = m[m.conn_id.isin(ids) & m.channel.isin(["trade", "book", "book_snapshot_periodic", "book_diff", "ticker"])]
            if not len(mm):
                continue
            t0 = int(cc.t_open_real.max()) + 10_000_000_000
            # window where all conns were alive: from last open to first last-message
            t1 = int(mm.groupby("conn_id").recv_real_ns.max().min()) - 10_000_000_000
            w = mm[(mm.recv_real_ns >= t0) & (mm.recv_real_ns <= t1)]
            for ch, wc in w.groupby("channel"):
                cnt = wc.groupby("key").conn_id.nunique()
                d = per_ch.setdefault(ch, [0, 0])
                d[0] += int(len(cnt))
                d[1] += int((cnt < len(ids)).sum())
        # A payload seen on only some concurrent connections is NOT necessarily loss: a venue that batches
        # per subscriber produces different byte-level payloads per connection. Interpret per channel:
        # trades (event-driven) should be identical everywhere; book streams may legitimately differ.
        v["cross_connection_payloads"] = {
            ch: {"n_keys": n, "not_on_every_conn": k, "share_identical": (1 - k / n) if n else None,
                 "rate_ci95": clopper_pearson(k, max(n, 1))}
            for ch, (n, k) in sorted(per_ch.items())}
        closes = R.table("closes")
        if len(closes):
            cv = closes[closes.venue == venue]
            reasons = cv.why.fillna("").str.split(":").str[0].value_counts().to_dict()
            v["closes_by_reason"] = reasons
        cf = R.table("conn_fail")
        v["connect_failures"] = int((cf.venue == venue).sum()) if len(cf) else 0
        out["venues"][venue] = v
    out["crossed_books"] = norm.get("crossed")
    R.save("h5", out)
    return out
