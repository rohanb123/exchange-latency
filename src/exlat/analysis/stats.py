"""Statistics helpers: block bootstrap, Clopper-Pearson, Wilson, Cliff's delta, Rayleigh."""
from __future__ import annotations

import json
import math
import os

import numpy as np
from scipy import stats as ss

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def load_params() -> dict:
    for p in (os.path.join(os.getcwd(), "config", "analysis.json"), os.path.join(ROOT, "config", "analysis.json")):
        if os.path.exists(p):
            with open(p) as f:
                return json.load(f)
    raise FileNotFoundError("config/analysis.json")


def block_bootstrap_ci(values: np.ndarray, times_ns: np.ndarray, stat=np.mean, block_s: float = 60.0,
                       n: int = 2000, alpha: float = 0.05, seed: int = 0):
    """Moving-block bootstrap by time blocks: resample whole blocks with replacement."""
    values = np.asarray(values, float)
    if len(values) == 0:
        return (math.nan, math.nan)
    blk = ((np.asarray(times_ns) - np.min(times_ns)) // int(block_s * 1e9)).astype(np.int64)
    uniq, inv = np.unique(blk, return_inverse=True)
    groups = [values[inv == g] for g in range(len(uniq))]
    rng = np.random.default_rng(seed)
    out = np.empty(n)
    for b in range(n):
        pick = rng.integers(0, len(groups), len(groups))
        out[b] = stat(np.concatenate([groups[i] for i in pick]))
    return (float(np.quantile(out, alpha / 2)), float(np.quantile(out, 1 - alpha / 2)))


def clopper_pearson(k: int, n: int, alpha: float = 0.05):
    if n == 0:
        return (math.nan, math.nan)
    lo = 0.0 if k == 0 else ss.beta.ppf(alpha / 2, k, n - k + 1)
    hi = 1.0 if k == n else ss.beta.ppf(1 - alpha / 2, k + 1, n - k)
    return (float(lo), float(hi))


def wilson(k: int, n: int, alpha: float = 0.05):
    if n == 0:
        return (math.nan, math.nan)
    z = ss.norm.ppf(1 - alpha / 2)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (float(c - h), float(c + h))


def cliffs_delta(a, b, max_n: int = 5000, seed: int = 0) -> float:
    rng = np.random.default_rng(seed)
    a = np.asarray(a)
    b = np.asarray(b)
    if len(a) > max_n:
        a = rng.choice(a, max_n, replace=False)
    if len(b) > max_n:
        b = rng.choice(b, max_n, replace=False)
    b_sorted = np.sort(b)
    gt = np.searchsorted(b_sorted, a, side="left").sum()
    lt = (len(b) - np.searchsorted(b_sorted, a, side="right")).sum()
    return float((gt - lt) / (len(a) * len(b)))


def rayleigh(times_ns: np.ndarray, period_ns: float):
    """Rayleigh resultant length R and p-value for phase concentration of t mod T."""
    t = np.asarray(times_ns, dtype=np.int64)
    if len(t) == 0:
        return 0.0, 1.0, 0.0
    # offsets from t[0] are < 2^53 ns, so float64 is exact here
    ph = 2 * np.pi * np.mod((t - t[0]).astype(np.float64), period_ns) / period_ns
    z = np.exp(1j * ph).mean()
    R = float(abs(z))
    n = len(t)
    Z = n * R * R
    p = float(math.exp(-Z) * (1 + (2 * Z - Z * Z) / (4 * n) - (24 * Z - 132 * Z**2 + 76 * Z**3 - 9 * Z**4) / (288 * n * n)))
    return R, max(min(p, 1.0), 0.0), float(np.angle(z))


def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return jsonable(o.tolist())
    return o


def save_json(path: str, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(jsonable(obj), f, indent=1)
