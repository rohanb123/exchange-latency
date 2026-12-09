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


def spectral_test(times_ns, p):
    w = welch_counts(times_ns, p["bin_ms"], p["welch_segment_bins"])
    if w is None:
        return None
    f, P, M = w
    sel = (f >= p["fmin_hz"]) & (f <= p["fmax_hz"])
    f, P = f[sel], P[sel]
    smooth = median_filter(P, size=p["smooth_bins"], mode="nearest")
    # Averaged periodogram of M segments ~ mean * Gamma(M, 1/M); the running median estimates
    # median(Gamma(M,1/M)) * mean, so rescale.
    med_g = ss.gamma.median(M, scale=1.0 / M)
    ratio = P / np.maximum(smooth, 1e-300) * med_g
    K = len(P)
    logp_single = ss.gamma.logsf(ratio * M, M)
    i = int(np.argmax(ratio))
    p_bonf = float(min(1.0, K * math.exp(logp_single[i])))
    return {"f": f, "P": P, "ratio": ratio, "logp": logp_single, "K": K, "M": M, "i_peak": i,
            "f_peak": float(f[i]), "p_bonf": p_bonf}


def fundamental(spec, alpha):
    """Highest-order subharmonic of the top peak that is itself significant."""
    f, logp, K = spec["f"], spec["logp"], spec["K"]
    fpk = spec["f_peak"]
    best = fpk
    for h in range(2, 11):
        fc = fpk / h
        if fc < f[0]:
            break
        j = int(np.argmin(np.abs(f - fc)))
        lo, hi = max(0, j - 1), min(len(f), j + 2)
        if K * math.exp(float(np.min(logp[lo:hi]))) < alpha:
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


def run(R, P):
    from . import plots
    from .data import first_arrivals
    p = P["h1"]
    alpha = P["alpha"]
    out = {"params": p, "alpha": alpha, "streams": []}
    specs = {}
    for venue in ("coinbase", "kraken", "bitstamp", "sim"):
        m = R.msgs(venue, columns=["venue", "conn_id", "read_id", "recv_real_ns", "channel", "exch_ts_ns", "exch_sem", "key"])
        if not len(m):
            continue
        u = first_arrivals(m)
        for v, ch in STREAMS:
            if v != venue:
                continue
            s = u[u.channel == ch]
            if not len(s):
                continue
            sem = s.exch_sem.mode().iat[0] if len(s) else "none"
            for domain in ("recv", "exch"):
                if domain == "recv":
                    tt = s.t_best.to_numpy(np.int64)
                else:
                    e = s.exch_ts_ns.dropna()
                    if not len(e):
                        continue
                    tt = np.unique(e.to_numpy(np.int64))
                res, spec = analyze_stream(tt, p, alpha, seed=P["seed"], surrogates=(domain == "recv"))
                res.update({"venue": venue, "channel": ch, "domain": domain, "exch_sem": sem})
                res["verdict"] = classify(res, domain, sem, p)
                out["streams"].append(res)
                if spec is not None:
                    specs[(venue, ch, domain)] = spec
    R.save("h1", out)
    plots.h1_figures(R, out, specs)
    return out
