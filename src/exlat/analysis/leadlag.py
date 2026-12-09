"""Cross-venue lead-lag at our vantage point (receive-time domain, one clock).

Two views: (1) cross-correlation of 10 ms mid returns, (2) discrete 'move races': for large
mid moves, which venue's feed crossed half its threshold first. Receive domain only; the
exchange-time domain needs cross-venue clock offsets we can only bound to ~ms (see clock.json).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .data import first_arrivals
from .stats import block_bootstrap_ci, wilson

VENUES = ("coinbase", "kraken", "bitstamp")


def mid_series(R, venue):
    b = R.table("bbo")
    if not len(b):
        return None
    b = b[b.venue == venue]
    m = R.msgs(venue, columns=["venue", "conn_id", "msg_id", "read_id", "recv_real_ns", "channel", "key"])
    if not len(m) or not len(b):
        return None
    j = b.merge(m[["conn_id", "msg_id", "key", "t_best"]], on=["conn_id", "msg_id"], how="inner")
    if not len(j):
        return None
    j["conn_id"] = j.conn_id
    u = first_arrivals(j.assign(channel="bbo"))
    return u[["t_best", "mid", "spread"]].sort_values("t_best")


def on_grid(s: pd.DataFrame, t0: int, t1: int, grid_ns: int):
    g = np.arange(t0, t1, grid_ns, dtype=np.int64)
    idx = np.searchsorted(s.t_best.to_numpy(np.int64), g, side="right") - 1
    mid = np.where(idx >= 0, s.mid.to_numpy()[np.clip(idx, 0, None)], np.nan)
    return g, mid


def ccf_peak(x, y, max_lag):
    """Lag (in grid steps) maximizing corr(x[t], y[t+lag]); positive => x leads y."""
    x = np.nan_to_num(x - np.nanmean(x))
    y = np.nan_to_num(y - np.nanmean(y))
    n = len(x)
    nfft = 1 << (2 * n - 1).bit_length()
    c = np.fft.irfft(np.conj(np.fft.rfft(x, nfft)) * np.fft.rfft(y, nfft), nfft)
    c = np.concatenate([c[-max_lag:], c[: max_lag + 1]]) / (np.std(x) * np.std(y) * n + 1e-300)
    lags = np.arange(-max_lag, max_lag + 1)
    k = int(np.argmax(c))
    # parabolic interpolation
    if 0 < k < len(c) - 1:
        a, b, cc = c[k - 1], c[k], c[k + 1]
        den = a - 2 * b + cc
        frac = 0.5 * (a - cc) / den if den else 0.0
    else:
        frac = 0.0
    return float(lags[k] + frac), float(c[k]), lags, c


def run(R, P):
    from . import plots
    p = P["leadlag"]
    series = {v: mid_series(R, v) for v in VENUES}
    series = {v: s for v, s in series.items() if s is not None and len(s) > 100}
    out = {"params": p, "venues": list(series)}
    if len(series) < 2:
        R.save("leadlag", out)
        return out
    t0 = max(int(s.t_best.iloc[0]) for s in series.values())
    t1 = min(int(s.t_best.iloc[-1]) for s in series.values())
    grid = int(p["grid_ms"] * 1e6)
    G = {}
    for v, s in series.items():
        g, mid = on_grid(s, t0, t1, grid)
        G[v] = mid
    step = int(p["return_ms"] / p["grid_ms"])
    rets = {v: np.log(m[step:]) - np.log(m[:-step]) for v, m in G.items()}
    # CCF per pair, computed per 15-minute chunk and summarized (keeps FFT sizes sane)
    chunk = int(900e3 / p["grid_ms"])
    ccf = {}
    curves = {}
    names = list(series)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            peaks = []
            acc = None
            for s0 in range(0, len(rets[a]) - chunk + 1, chunk):
                pk, val, lags, c = ccf_peak(rets[a][s0:s0 + chunk], rets[b][s0:s0 + chunk], int(p["max_lag_ms"] / p["grid_ms"]))
                peaks.append(pk * p["grid_ms"])
                acc = c if acc is None else acc + c
            if acc is None:
                continue
            kk = int(np.argmax(acc))
            ccf[f"{a}->{b}"] = {"peak_lag_ms_median_over_chunks": float(np.median(peaks)),
                                "peak_lag_ms_iqr": [float(np.quantile(peaks, .25)), float(np.quantile(peaks, .75))],
                                "pooled_peak_lag_ms": float(lags[kk] * p["grid_ms"]), "n_chunks": len(peaks),
                                "interpretation": "positive => first venue leads"}
            curves[(a, b)] = (lags * p["grid_ms"], acc / len(peaks))
    out["ccf"] = ccf
    # move races
    lb = int(p["move_lookback_ms"] / p["grid_ms"])
    thr = {}
    for v, m in G.items():
        ch = np.abs(m[lb:] - m[:-lb])
        thr[v] = float(np.nanquantile(ch, p["move_quantile"]))
    cand = []
    for v, m in G.items():
        ch = m[lb:] - m[:-lb]
        hit = np.where(np.abs(ch) > thr[v])[0] + lb
        cand.extend((int(h), v, float(np.sign(ch[h - lb]))) for h in hit)
    cand.sort()
    events = []
    last = -10**12
    refr = int(p["refractory_ms"] / p["grid_ms"])
    for h, v, d in cand:
        if h - last < refr:
            continue
        last = h
        events.append((h, d))
    rows = []
    for h, d in events:
        lo, hi = max(0, h - int(100 / p["grid_ms"])), min(len(next(iter(G.values()))), h + int(2000 / p["grid_ms"]))
        cross = {}
        for v, m in G.items():
            base = m[lo]
            if np.isnan(base):
                continue
            target = base + d * thr[v] / 2
            seg = m[lo:hi]
            hit = np.where((seg - target) * d >= 0)[0]
            if len(hit):
                cross[v] = (lo + int(hit[0])) * p["grid_ms"]
        if len(cross) >= 2:
            w = min(cross, key=cross.get)
            rows.append({"t": int(t0 + h * grid), "winner": w, **{f"tau_{v}": cross.get(v) for v in G}})
    ev = pd.DataFrame(rows)
    races = {"n_events": int(len(ev)), "thresholds_usd": thr}
    if len(ev):
        n = len(ev)
        races["win_share"] = {v: {"share": float((ev.winner == v).mean()), "ci95": wilson(int((ev.winner == v).sum()), n)}
                              for v in G}
        pair = {}
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = names[i], names[j]
                both = ev[[f"tau_{a}", f"tau_{b}"]].dropna()
                if len(both) < 20:
                    continue
                lead = (both[f"tau_{b}"] - both[f"tau_{a}"]).to_numpy()
                tt = ev.loc[both.index, "t"].to_numpy()
                pair[f"{a}_vs_{b}"] = {"n": int(len(lead)), "median_lead_ms": float(np.median(lead)),
                                       "ci95": block_bootstrap_ci(lead, tt, stat=np.median, n=P["bootstrap_resamples"],
                                                                  seed=P["seed"]),
                                       "a_first_frac": float(np.mean(lead > 0))}
        races["pairwise"] = pair
    out["move_races"] = races
    R.save("leadlag", out)
    plots.leadlag_figures(R, out, curves)
    return out
