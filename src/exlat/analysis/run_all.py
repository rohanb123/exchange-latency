"""Run every analysis in dependency order."""
from __future__ import annotations

import json
import os
import time
import traceback

from .data import Run
from .stats import load_params


def analyze(run_id: str, data_dir: str = "data", only=None):
    from . import clock_latency, fanout, h1_timers, h3_lag, h5_integrity, leadlag, v1_timestamps
    P = load_params()
    R = Run(run_id, data_dir)
    ps = os.path.join(R.pq, "pcap_summary.json")
    if os.path.exists(ps):
        R.save("_pcap_summary", json.load(open(ps)))
    steps = [("clock", clock_latency), ("v1", v1_timestamps), ("h1", h1_timers), ("h3", h3_lag),
             ("fanout", fanout), ("h5", h5_integrity), ("leadlag", leadlag)]
    status = {}
    for name, mod in steps:
        if only and name not in only:
            continue
        t0 = time.time()
        try:
            mod.run(R, P)
            status[name] = f"ok ({time.time() - t0:.1f}s)"
        except Exception as e:  # noqa: BLE001 -- keep going; report the failure honestly
            status[name] = f"FAILED: {e!r}"
            traceback.print_exc()
        print(f"analyze {name}: {status[name]}")
    R.save("_status", status)
    return status
