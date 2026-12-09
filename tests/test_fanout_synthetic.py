import numpy as np
import pandas as pd

from exlat.analysis.fanout import analyze_venue
from exlat.analysis.stats import load_params

P = load_params()


class FakeRun:
    def __init__(self, conns, msgs):
        self.conns = conns
        self._m = msgs
        self.has_kernel = False

    def msgs(self, venue, columns=None):
        m = self._m.copy()
        m["t_best"] = m["recv_real_ns"]
        return m


def make(order_rule: str, n_blocks=12, n_msgs=300, k=4, seed=0):
    rng = np.random.default_rng(seed)
    conns, rows = [], []
    t = 1_000_000_000_000
    cid = 0
    for b in range(n_blocks):
        perm = rng.permutation(k)
        ids = {}
        for rank, slot in enumerate(perm):
            cid += 1
            ids[slot] = f"x-{cid:04d}"
            conns.append({"conn_id": ids[slot], "venue": "x", "slot": int(slot), "block": b, "rank": rank,
                          "rip": "1.1.1.1", "t_open_real": t})
        sub_order = [ids[s] for s in perm]
        for i in range(n_msgs):
            t += 20_000_000
            key = b * 100000 + i
            if order_rule == "subscription":
                order = sub_order
            else:
                order = list(rng.permutation(sub_order))
            for pos, c in enumerate(order):
                rows.append({"venue": "x", "conn_id": c, "read_id": i, "recv_real_ns": t + 11_000_000_000 + pos * 40_000
                             + int(rng.integers(0, 5_000)), "channel": "book", "key": key})
        t += 20_000_000_000
    return FakeRun(pd.DataFrame(conns), pd.DataFrame(rows))


def test_detects_subscription_order():
    res, _ = analyze_venue(make("subscription"), "x", P)
    assert res["F1_perm_p"] < 0.01 and res["F1_win_share_by_subrank_mean"][0] > 0.95
    assert res["F2_kendall_W_median"] > 0.9
    assert 35 < res["F4_gap12_us_median"] < 45


def test_random_order_is_null():
    res, _ = analyze_venue(make("random", seed=3), "x", P)
    assert res["F1_perm_p"] > 0.05
    assert res["F2_kendall_W_median"] < 0.1
    assert all(0.15 < w < 0.35 for w in res["F1_win_share_by_subrank_mean"])
