import numpy as np
import pytest

from exlat.analysis.clock_latency import min_rtt_per_window, ntp_offset
from exlat.analysis.fanout import kendalls_w
from exlat.analysis.h5_integrity import id_gaps
from exlat.analysis.stats import clopper_pearson, cliffs_delta, rayleigh, wilson
from exlat.clocklog import parse_chrony_csv


def test_ntp_symmetric_recovers_offset_exactly():
    theta, d = 3_250_000, 400_000  # remote ahead by 3.25 ms, 0.4 ms each way
    t1 = np.array([10_000_000_000])
    t2 = t1 + d + theta
    t3 = t2 + 25_000
    t4 = t3 - theta + d
    off, rtt = ntp_offset(t1, t2, t3, t4)
    assert off[0] == theta and rtt[0] == 2 * d


def test_ntp_asymmetric_error_is_half_difference():
    theta, up, down = 1_000_000, 700_000, 300_000
    t1 = np.array([0])
    t2 = t1 + up + theta
    t3 = t2
    t4 = t3 - theta + down
    off, _ = ntp_offset(t1, t2, t3, t4)
    assert off[0] - theta == (up - down) / 2


def test_min_rtt_selection():
    t = np.arange(10) * 60_000_000_000
    rtt = np.array([5, 3, 9, 4, 8, 7, 2, 6, 9, 9])
    off = rtt * 10
    best = min_rtt_per_window(t, off, rtt, window_s=300)
    assert best.rtt.tolist() == [3, 2]


def test_chrony_csv_parse():
    line = "A9FEA97B,169.254.169.123,4,1796768694.123456789,0.000001234,-0.000000567,0.000002345,-12.345,0.001,0.010,0.000123,0.000456,16.1,Normal"
    d = parse_chrony_csv(line)
    assert d["stratum"] == 4 and d["ref_name"] == "169.254.169.123"
    assert d["sys_offset_s"] == pytest.approx(1.234e-6) and d["leap_status"] == "Normal"


def test_id_gaps():
    assert id_gaps(np.arange(100))["gaps"] == 0
    r = id_gaps(np.array([1, 2, 3, 7, 8, 8, 6]))
    assert r["gaps"] == 1 and r["missing"] == 3 and r["dups"] == 1 and r["reorders"] == 1


def test_clopper_pearson_and_wilson():
    lo, hi = clopper_pearson(0, 1000)
    assert lo == 0 and 0.0036 < hi < 0.0038
    lo, hi = clopper_pearson(5, 10)
    assert lo == pytest.approx(0.187, abs=1e-3) and hi == pytest.approx(0.813, abs=1e-3)
    lo, hi = wilson(50, 100)
    assert lo == pytest.approx(0.404, abs=1e-3)


def test_cliffs_delta():
    assert cliffs_delta([10, 11, 12], [1, 2, 3]) == 1.0
    assert cliffs_delta([1, 2], [1, 2]) == 0.0


def test_rayleigh():
    t = (np.arange(1000) * 50_000_000).astype(np.int64)
    R, p, _ = rayleigh(t, 50_000_000)
    assert R > 0.999 and p < 1e-10
    rng = np.random.default_rng(1)
    R2, p2, _ = rayleigh(np.sort(rng.integers(0, 10**12, 1000)), 50_000_000)
    assert R2 < 0.1


def test_kendalls_w():
    fixed = np.tile([1, 2, 3, 4], (200, 1)).astype(float)
    W, p = kendalls_w(fixed)
    assert W == pytest.approx(1.0) and p < 1e-10
    rng = np.random.default_rng(0)
    rnd = np.array([rng.permutation(4) + 1 for _ in range(200)], dtype=float)
    W2, p2 = kendalls_w(rnd)
    assert W2 < 0.05
