"""H3: on one connection, a trade arrives before the book update reflecting it; the lag is
~Uniform(0, T) for a timer-batched book stream (network path cancels: same TCP connection)."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats as ss

from .stats import block_bootstrap_ci

BOOK = {"coinbase": ["book"], "kraken": ["book"], "bitstamp": ["book_snapshot_periodic", "book_diff"], "sim": ["book"]}


def lags_for(m: pd.DataFrame, book_ch: str, max_lag_ns: int):
    rows = []
    for cid, g in m.groupby("conn_id"):
        tr = g[(g.channel == "trade") & g.exch_ts_ns.notna()]
        bk = g[(g.channel == book_ch) & g.exch_ts_ns.notna()]
        if not len(tr) or not len(bk):
            continue
        bk = bk.sort_values("msg_id")
        # book exchange timestamps can be non-monotone; use running max to search
        be = np.maximum.accumulate(bk.exch_ts_ns.to_numpy(np.int64))
        bt = bk.t_best.to_numpy(np.int64)
        te = tr.exch_ts_ns.to_numpy(np.int64)
        tt = tr.t_best.to_numpy(np.int64)
        j = np.searchsorted(be, te, side="left")
        ok = j < len(be)
        lag = np.full(len(te), np.iinfo(np.int64).max)
        lag[ok] = bt[j[ok]] - tt[ok]
        sel = ok & (np.abs(lag) <= max_lag_ns)
        rows.append(pd.DataFrame({"conn_id": cid, "t": tt[sel], "lag_ns": lag[sel]}))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=["conn_id", "t", "lag_ns"])


def run(R, P):
    from . import plots
    p = P["h3"]
    h1 = R.load_result("h1") or {"streams": []}
    periods = {(s["venue"], s["channel"]): s.get("period_ms") for s in h1["streams"]
               if s.get("domain") == "recv" and s.get("verdict") == "timer"}
    out = {"params": p, "pairs": []}
    lagsets = {}
    for venue, chans in BOOK.items():
        m = R.msgs(venue, columns=["venue", "conn_id", "msg_id", "read_id", "recv_real_ns", "channel", "exch_ts_ns"])
        if not len(m):
            continue
        for ch in chans:
            L = lags_for(m, ch, int(p["max_lag_ms"] * 1e6))
            if not len(L):
                continue
            lag_ms = L.lag_ns.to_numpy() / 1e6
            T = periods.get((venue, ch))
            res = {"venue": venue, "book_channel": ch, "n": int(len(L)), "book_period_ms": T,
                   "lag_ms_quantiles": {q: float(np.quantile(lag_ms, float(q))) for q in ("0.05", "0.25", "0.5", "0.75", "0.95")},
                   "mean_lag_ms": float(lag_ms.mean()),
                   "mean_lag_ci95": block_bootstrap_ci(lag_ms, L.t.to_numpy(), n=P["bootstrap_resamples"], seed=P["seed"]),
                   "frac_negative": float(np.mean(lag_ms < 0))}
            if T:
                pos = lag_ms[(lag_ms >= 0) & (lag_ms <= 2 * T)]
                D, pks = ss.kstest(pos, "uniform", args=(0, T)) if len(pos) else (math.nan, math.nan)
                res.update({"ks_D_vs_uniform_0_T": float(D), "mean_over_half_T": float(lag_ms.mean() / (T / 2))})
                ok = (D < p["ks_max_D"]) and abs(res["mean_over_half_T"] - 1) <= p["mean_within_frac"]
                res["verdict"] = "supported: lag ~ Uniform(0,T)" if ok else "refuted: lag not Uniform(0,T)"
            else:
                res["verdict"] = ("book not timer-driven; lag concentrated near 0" if np.quantile(lag_ms, 0.5) < 5
                                  else "book not timer-driven; lag not concentrated")
            out["pairs"].append(res)
            lagsets[(venue, ch)] = (lag_ms, T)
    R.save("h3", out)
    plots.h3_figures(R, out, lagsets)
    return out
