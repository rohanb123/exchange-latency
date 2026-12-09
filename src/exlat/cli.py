"""exlat command line."""
from __future__ import annotations

import argparse
import os
import sys


def _latest_run(data_dir: str) -> str:
    raw = os.path.join(data_dir, "raw")
    runs = sorted(os.listdir(raw), key=lambda r: os.path.getmtime(os.path.join(raw, r)))
    if not runs:
        sys.exit("no runs found")
    return runs[-1]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="exlat")
    ap.add_argument("--data-dir", default="data")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("capture")
    c.add_argument("--venue", required=True, choices=["coinbase", "kraken", "bitstamp"])
    c.add_argument("--run-id", required=True)
    c.add_argument("--duration", type=float, default=14400)
    c.add_argument("--k", type=int, default=4, help="parallel connections (fan-out experiment)")
    c.add_argument("--block", type=float, default=900, help="seconds per randomized block")
    c.add_argument("--spacing", type=float, default=2.0, help="seconds between connects in a block")
    c.add_argument("--seed", type=int, default=None)
    c.add_argument("--keylog", default=None)

    cl = sub.add_parser("clocklog")
    cl.add_argument("--run-id", required=True)
    cl.add_argument("--duration", type=float, default=14400)

    for name in ("normalize", "pcap", "analyze", "report", "all"):
        p = sub.add_parser(name)
        p.add_argument("--run-id", default=None)

    s = sub.add_parser("simulate")
    s.add_argument("--run-id", default="sim")
    s.add_argument("--duration", type=float, default=1800)
    s.add_argument("--block", type=float, default=120)
    s.add_argument("--book-period-ms", type=float, default=None)
    s.add_argument("--fanout-order", choices=["subscription", "random", "reverse"], default=None)
    s.add_argument("--fanout-gap-us", type=float, default=None)
    s.add_argument("--per-conn-timer", action="store_true")

    a = ap.parse_args(argv)
    if a.cmd == "capture":
        from .capture.run import main_capture
        seed = a.seed if a.seed is not None else 20261209 + ["coinbase", "kraken", "bitstamp"].index(a.venue)
        return main_capture(a.venue, a.run_id, a.duration, a.k, a.block, a.spacing, seed, a.data_dir, a.keylog)
    if a.cmd == "clocklog":
        from .clocklog import main_clocklog
        return main_clocklog(a.run_id, a.duration, data_dir=a.data_dir)
    if a.cmd == "simulate":
        from .simulate import main_simulate
        extra = []
        for flag, val in (("--book-period-ms", a.book_period_ms), ("--fanout-order", a.fanout_order),
                          ("--fanout-gap-us", a.fanout_gap_us)):
            if val is not None:
                extra += [flag, str(val)]
        if a.per_conn_timer:
            extra.append("--per-conn-timer")
        return main_simulate(a.run_id, a.duration, a.data_dir, a.block, extra)
    run = a.run_id or _latest_run(a.data_dir)
    if a.cmd in ("normalize", "all"):
        from .normalize.build import build
        build(run, a.data_dir)
    if a.cmd in ("pcap", "all"):
        from .pcapx.correlate import run_pcap
        run_pcap(run, a.data_dir)
    if a.cmd in ("analyze", "all"):
        from .analysis.run_all import analyze
        analyze(run, a.data_dir)
    if a.cmd in ("report", "all"):
        from .report import build_report
        build_report(run, a.data_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
