"""V1: how much later than the kernel (pcap) do our application timestamps see each read?"""
from __future__ import annotations

import numpy as np
import pandas as pd


def run(R, P):
    from . import plots
    km = R.kernel_map
    if not len(km):
        res = {"available": False}
        R.save("v1", res)
        return res
    summ = R.load_result("_pcap_summary") or {}
    km = km[km.matched]
    d = km.app_minus_kernel_ns.astype(np.int64).to_numpy() / 1e3
    res = {"available": True, "n_reads": int(len(km)),
           "match_rate_overall": float(len(km) / max(1, len(R.kernel_map))),
           "app_minus_kernel_us": {q: float(np.quantile(d, float(q))) for q in ("0.01", "0.5", "0.9", "0.99", "0.999")},
           "max_us": float(d.max()), "negative_frac": float(np.mean(d < 0)), "by_venue": {}}
    for v, g in km.groupby("venue"):
        x = g.app_minus_kernel_ns.astype(np.int64).to_numpy() / 1e3
        res["by_venue"][v] = {q: float(np.quantile(x, float(q))) for q in ("0.5", "0.99", "0.999")}
    reads = R.table("reads", columns=["conn_id", "read_id", "nbytes", "n_msgs"])
    j = km.merge(reads, on=["conn_id", "read_id"], how="left")
    if len(j):
        big = j.nbytes > j.nbytes.quantile(0.9)
        res["by_read_size_us_p50"] = {"top_decile_bytes": float(j[big].app_minus_kernel_ns.astype(np.int64).median() / 1e3),
                                      "rest": float(j[~big].app_minus_kernel_ns.astype(np.int64).median() / 1e3)}
        res["multi_record_read_frac"] = float((j.n_records > 1).mean())
    loop = R.table("loop")
    if len(loop):
        res["loop_overshoots_over_200us"] = int(len(loop))
        res["loop_overshoot_us_p99"] = float(np.quantile(loop.over_ns, 0.99) / 1e3)
    R.save("v1", res)
    plots.v1_figures(R, km)
    return res
