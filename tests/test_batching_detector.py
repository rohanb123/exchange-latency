import numpy as np

from exlat.analysis.h1_timers import analyze_stream, classify
from exlat.analysis.stats import load_params

P = load_params()
p = dict(P["h1"], n_surrogates=0)
T0 = 1_796_768_694_000_000_000


def timer(period_ms, hours, jitter_ms, thin=0.0, seed=0):
    rng = np.random.default_rng(seed)
    n = int(hours * 3600e3 / period_ms)
    t = T0 + (np.arange(n) * period_ms * 1e6).astype(np.int64)
    t = t[rng.random(n) >= thin]
    return np.sort(t + (rng.normal(0, jitter_ms, len(t)) * 1e6).astype(np.int64))


def test_recovers_50ms_timer():
    t = timer(50.0, 1.0, 3.0)
    res, _ = analyze_stream(t, p, 0.01, surrogates=False)
    assert res["significant"]
    assert abs(res["period_ms"] - 50.0) < 0.001
    assert classify(res, "recv", "event", p) == "timer"


def test_recovers_odd_period_with_thinning():
    t = timer(325.0, 1.0, 1.0, thin=0.5, seed=3)
    res, _ = analyze_stream(t, p, 0.01, surrogates=False)
    assert res["significant"] and abs(res["period_ms"] - 325.0) < 0.01


def test_poisson_not_significant():
    rng = np.random.default_rng(7)
    fp = 0
    for i in range(40):
        n = 20 * 1800
        t = np.sort(T0 + rng.integers(0, int(1800e9), n))
        res, _ = analyze_stream(t, p, 0.01, surrogates=False)
        fp += res["significant"]
    assert fp <= 2  # expected 0.4 at alpha=0.01


def test_wall_clock_anchoring():
    t = timer(100.0, 1.0, 0.5)
    res, _ = analyze_stream(t, p, 0.01, surrogates=False)
    assert res["phase_spread_ms"] < 1.0
