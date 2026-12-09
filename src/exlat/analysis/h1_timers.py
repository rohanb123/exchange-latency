"""H1: which streams are published on a fixed internal timer (and what period), vs event-driven."""
from __future__ import annotations

import math

import numpy as np
from scipy import stats as ss
from scipy.ndimage import median_filter

from .stats import rayleigh


def welch_counts(times_ns: np.ndarray, bin_ms: float, seg_bins: int):
    t = np.asarray(times_ns, dtype=np.int64)
    rel = (t - t.min()) // int(bin_ms * 1e6)
    counts = np.bincount(rel).astype(np.float64)
    nseg = len(counts) // seg_bins
    if nseg < 2:
        seg_bins = max(1024, 2 ** int(math.log2(max(len(counts) // 4, 1024))))
        nseg = len(counts) // seg_bins
    if nseg < 1:
        return None
    x = counts[: nseg * seg_bins].reshape(nseg, seg_bins)
    x = x - x.mean(axis=1, keepdims=True)
    P = (np.abs(np.fft.rfft(x, axis=1)) ** 2).mean(axis=0)
    f = np.fft.rfftfreq(seg_bins, d=bin_ms / 1000.0)
    return f, P, nseg


_NULL_CACHE: dict = {}


def null_max_ratio(K: int, M: int, smooth_bins: int, n_sim: int = 1000, seed: int = 12345) -> np.ndarray:
    """Null distribution of max(P/smooth(P)) for a white Welch spectrum (M segments, K bins).

    Simulated directly (Gamma(M, 1/M) ordinates + the same running-median smoothing), so the
    noise of the smoother is included -- the closed-form Bonferroni bound alone is anti-conservative.
    """
    key = (K, M, smooth_bins)
    if key not in _NULL_CACHE:
        rng = np.random.default_rng(seed)
        out = np.empty(n_sim)
        for i in range(n_sim):
            z = rng.gamma(M, 1.0 / M, K)
            out[i] = np.max(z / median_filter(z, size=smooth_bins, mode="nearest"))
        _NULL_CACHE[key] = np.sort(out)
    return _NULL_CACHE[key]


def p_from_null(null_sorted: np.ndarray, c: float) -> float:
    k = len(null_sorted) - np.searchsorted(null_sorted, c, side="left")
    return float((k + 1) / (len(null_sorted) + 1))


def spectral_test(times_ns, p):
    w = welch_counts(times_ns, p["bin_ms"], p["welch_segment_bins"])
    if w is None:
        return None
    f, P, M = w
    sel = (f >= p["fmin_hz"]) & (f <= p["fmax_hz"])
    f, P = f[sel], P[sel]
    ratio = P / np.maximum(median_filter(P, size=p["smooth_bins"], mode="nearest"), 1e-300)
    K = len(P)
    null = null_max_ratio(K, M, p["smooth_bins"])
    i = int(np.argmax(ratio))
    return {"f": f, "P": P, "ratio": ratio, "null": null, "K": K, "M": M, "i_peak": i,
            "f_peak": float(f[i]), "p_bonf": p_from_null(null, float(ratio[i]))}


def fundamental(spec, alpha):
    """Highest-order subharmonic of the top peak that is itself significant (family-wise, via the null max)."""
    f, ratio, null = spec["f"], spec["ratio"], spec["null"]
    fpk = spec["f_peak"]
    best = fpk
    for h in range(2, 11):
        fc = fpk / h
        if fc < f[0]:
            break
        j = int(np.argmin(np.abs(f - fc)))
        lo, hi = max(0, j - 1), min(len(f), j + 2)
        if p_from_null(null, float(np.max(ratio[lo:hi]))) < alpha:
            best = fc
    return best


def refine_period(times_ns, T0_ns: float, rel_width: float, n_grid: int = 301, max_events: int = 60000, seed: int = 0):
    t = np.asarray(times_ns, dtype=np.int64)
    if len(t) > max_events:
        rng = np.random.default_rng(seed)
        t = np.sort(rng.choice(t, max_events, replace=False))
    tt = (t - t[0]).astype(np.float64)
    best = (0.0, T0_ns)
    for width in (rel_width, rel_width / 50, rel_width / 2500):
        grid = best[1] * (1 + np.linspace(-width, width, n_grid))
        Rs = np.array([abs(np.exp(2j * np.pi * np.mod(tt, T) / T).mean()) for T in grid])
        k = int(np.argmax(Rs))
        best = (float(Rs[k]), float(grid[k]))
    return best[1], best[0]


def comb_fraction(times_ns, T_ns, tol_ms):
    dt = np.diff(np.sort(np.asarray(times_ns, dtype=np.int64))).astype(np.float64)
    if len(dt) == 0:
        return math.nan
    k = np.clip(np.round(dt / T_ns), 1, 4)
    return float(np.mean(np.abs(dt - k * T_ns) <= tol_ms * 1e6))


def phase_blocks(times_ns, T_ns, block_s=900):
    """Circular mean phase (ms, relative to the epoch grid) per block: stable => anchored to wall clock."""
    t = np.asarray(times_ns, dtype=np.int64)
    blk = (t - t.min()) // int(block_s * 1e9)
    out = []
    for b in np.unique(blk):
        tb = t[blk == b]
        # absolute epoch phase (integer arithmetic): stable across blocks => anchored to wall clock
        ph = 2 * np.pi * (np.mod(tb, int(round(T_ns)))).astype(np.float64) / round(T_ns)
        z = np.exp(1j * ph).mean()
        out.append({"block": int(b), "phase_ms": float((np.angle(z) % (2 * np.pi)) / (2 * np.pi) * T_ns / 1e6),
                    "R": float(abs(z)), "n": int(len(tb))})
    return out


def circ_spread_ms(blocks, T_ns):
    if len(blocks) < 2:
        return math.nan
    ang = np.array([b["phase_ms"] for b in blocks]) / (T_ns / 1e6) * 2 * np.pi
    R = abs(np.exp(1j * ang).mean())
    return float(math.sqrt(max(0.0, -2 * math.log(max(R, 1e-12)))) / (2 * np.pi) * T_ns / 1e6)


def analyze_stream(times_ns, p, alpha, seed=0, surrogates=True):
    times_ns = np.sort(np.asarray(times_ns, dtype=np.int64))
    n = len(times_ns)
    res = {"n": int(n)}
    if n < p["min_messages"]:
        res["verdict"] = "insufficient_data"
        return res, None
    dur_s = (times_ns[-1] - times_ns[0]) / 1e9
    res["rate_hz"] = n / dur_s if dur_s > 0 else math.nan
    spec = spectral_test(times_ns, p)
    if spec is None:
        res["verdict"] = "insufficient_data"
        return res, None
    res["p_bonf"] = spec["p_bonf"]
    res["f_peak_hz"] = spec["f_peak"]
    res["peak_ratio"] = float(spec["ratio"][spec["i_peak"]])
    dt = np.diff(times_ns) / 1e6
    res["interarrival_ms"] = {q: float(np.quantile(dt, float(q))) for q in ("0.05", "0.5", "0.95")}
    significant = spec["p_bonf"] < alpha
    if significant:
        f0 = fundamental(spec, alpha)
        T0 = 1e9 / f0
        df = 1.0 / (p["welch_segment_bins"] * p["bin_ms"] / 1000.0)
        T, R = refine_period(times_ns, T0, rel_width=2 * df / f0, seed=seed)
        R_all, p_ray, _ = rayleigh(times_ns, T)
        blocks = phase_blocks(times_ns, T)
        res.update({"period_ms": T / 1e6, "rayleigh_R": R_all, "rayleigh_logp_approx": -len(times_ns) * R_all ** 2,
                    "comb_fraction": comb_fraction(times_ns, T, p["comb_tol_ms"]),
                    "phase_blocks": blocks, "phase_spread_ms": circ_spread_ms(blocks, T)})
    if surrogates:
        rng = np.random.default_rng(seed)
        fp = 0
        ns = p["n_surrogates"]
        for _ in range(ns):
            sur = np.sort(rng.integers(times_ns[0], times_ns[-1], n))
            s2 = spectral_test(sur, p)
            fp += int(s2 is not None and s2["p_bonf"] < alpha)
        res["surrogate_fp_rate"] = fp / ns
    res["significant"] = bool(significant)
    return res, spec


def classify(res, domain, sem, p):
    if res.get("verdict") == "insufficient_data":
        return "insufficient_data"
    if not res.get("significant"):
        return "event_driven_or_aperiodic"
    if domain == "exch" and sem in ("publish",):
        return "timer" if res["rayleigh_R"] >= p["rayleigh_min_R_publish"] else "periodic_component"
    return "timer" if (res["comb_fraction"] >= p["comb_min_fraction"] or res["rayleigh_R"] >= p["rayleigh_min_R_publish"]) \
        else "periodic_component"


STREAMS = [
    ("coinbase", "book"), ("coinbase", "trade"), ("coinbase", "ticker"), ("coinbase", "heartbeat"),
    ("kraken", "book"), ("kraken", "trade"), ("kraken", "ticker"), ("kraken", "heartbeat"),
    ("bitstamp", "book_snapshot_periodic"), ("bitstamp", "book_diff"), ("bitstamp", "trade"),
    ("sim", "book"), ("sim", "trade"), ("sim", "heartbeat"),
]


def conn_phase(times_ns, T_ns):
    """Circular mean phase (radians) of absolute epoch times modulo T."""
    Ti = int(round(T_ns))
    ph = 2 * np.pi * np.mod(np.asarray(times_ns, dtype=np.int64), Ti).astype(np.float64) / Ti
    return float(np.angle(np.exp(1j * ph).mean()))


def aggregate(per_conn, p, alpha, domain, sem):
    """Combine per-connection results into one stream-level verdict."""
    ok = [r for r in per_conn if r.get("verdict") != "insufficient_data"]
    if not ok:
        return {"verdict": "insufficient_data", "n_conns": len(per_conn)}
    sig = [r for r in ok if r.get("significant")]
    verdicts = [classify(r, domain, sem, p) for r in ok]
    top = max(set(verdicts), key=verdicts.count)
    agg = {"n_conns": len(ok), "frac_conns_significant": len(sig) / len(ok), "verdict": top,
           "verdict_share": verdicts.count(top) / len(ok), "n": int(sum(r["n"] for r in ok)),
           "rate_hz": float(np.median([r["rate_hz"] for r in ok])),
           "p_bonf": float(np.median([r["p_bonf"] for r in ok]))}
    if sig:
        per = np.array([r["period_ms"] for r in sig])
        agg.update({"period_ms": float(np.median(per)), "period_ms_iqr": [float(np.quantile(per, .25)), float(np.quantile(per, .75))],
                    "rayleigh_R": float(np.median([r["rayleigh_R"] for r in sig])),
                    "comb_fraction": float(np.median([r["comb_fraction"] for r in sig]))})
    return agg


def pick_conns(m, min_n, max_conns):
    counts = m.groupby("conn_id").size()
    ids = sorted(counts[counts >= min_n].index)
    if len(ids) > max_conns:
        idx = np.linspace(0, len(ids) - 1, max_conns).round().astype(int)
        ids = [ids[i] for i in sorted(set(idx))]
    return ids


def run(R, P):
    """H1 per connection: venues may batch per subscriber, so streams are never merged across connections."""
    from . import plots
    p = P["h1"]
    alpha = P["alpha"]
    max_conns = p.get("max_conns", 24)
    out = {"params": p, "alpha": alpha, "streams": []}
    specs = {}
    for venue in ("coinbase", "kraken", "bitstamp", "sim"):
        m = R.msgs(venue, columns=["venue", "conn_id", "read_id", "recv_real_ns", "channel", "exch_ts_ns", "exch_sem", "key"])
        if not len(m):
            continue
        for v, ch in STREAMS:
            if v != venue:
                continue
            s = m[m.channel == ch]
            if not len(s):
                continue
            sem = s.exch_sem.mode().iat[0]
            ids = pick_conns(s, p["min_messages"], max_conns)
            if not ids:
                out["streams"].append({"venue": venue, "channel": ch, "domain": "recv", "exch_sem": sem,
                                       "verdict": "insufficient_data", "n": int(len(s)), "n_conns": 0})
                continue
            rep = max(ids, key=lambda c: (s.conn_id == c).sum())
            groups = {c: g for c, g in s[s.conn_id.isin(ids)].groupby("conn_id")}
            for domain in ("recv", "exch"):
                per_conn, times = [], {}
                for cid in ids:
                    g = groups[cid]
                    if domain == "recv":
                        tt = np.sort(g.t_best.to_numpy(np.int64))
                    else:
                        e = g.exch_ts_ns.dropna()
                        if not len(e):
                            continue
                        tt = np.unique(e.to_numpy(np.int64))
                    times[cid] = tt
                    r, spec = analyze_stream(tt, p, alpha, seed=P["seed"], surrogates=(domain == "recv" and cid == rep))
                    r["conn_id"] = cid
                    per_conn.append(r)
                    if cid == rep and spec is not None:
                        specs[(venue, ch, domain)] = spec
                if not per_conn:
                    continue
                agg = aggregate(per_conn, p, alpha, domain, sem)
                agg.update({"venue": venue, "channel": ch, "domain": domain, "exch_sem": sem, "rep_conn": rep})
                if domain == "recv":
                    agg["surrogate_fp_rate"] = next((r.get("surrogate_fp_rate") for r in per_conn if r["conn_id"] == rep), None)
                # shared-vs-per-connection timer: compare each connection's phase on a common period
                if agg.get("period_ms") and len(times) >= 3:
                    T = agg["period_ms"] * 1e6
                    phases = np.array([conn_phase(t, T) for t in times.values()])
                    z = np.exp(1j * phases).mean()
                    Rx = float(abs(z))
                    n = len(phases)
                    agg["phase_across_conns_R"] = Rx
                    agg["phase_across_conns_p"] = float(np.exp(-n * Rx * Rx))
                    agg["phase_across_conns_ms"] = [float((ph % (2 * np.pi)) / (2 * np.pi) * T / 1e6) for ph in phases]
                    agg["timer_scope"] = ("shared (same phase on every connection)" if Rx >= 0.8 and agg["phase_across_conns_p"] < alpha
                                          else "per-connection (independent phase per connection)" if Rx < 0.5
                                          else "unclear")
                # phase stability over time within the representative connection
                rp = next((r for r in per_conn if r["conn_id"] == rep), None)
                if rp and rp.get("phase_spread_ms") is not None:
                    agg["phase_spread_ms_rep"] = rp["phase_spread_ms"]
                agg["per_conn"] = [{k: r.get(k) for k in ("conn_id", "n", "significant", "period_ms", "rayleigh_R",
                                                          "comb_fraction", "p_bonf")} for r in per_conn]
                out["streams"].append(agg)
    R.save("h1", out)
    plots.h1_figures(R, out, specs)
    return out
