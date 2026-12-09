"""Live check: connect once to each venue for ~20 s, then print what arrived per channel.

Run before any capture; exchanges change their feeds. Uses the real capture code (k=1).
"""
import json
import os
import subprocess
import sys
import time

RUN = "probe-" + time.strftime("%Y%m%dT%H%M%S", time.gmtime())
PY = sys.executable
procs = [subprocess.Popen([PY, "-m", "exlat.cli", "capture", "--venue", v, "--run-id", RUN, "--duration", "20",
                           "--k", "1", "--block", "60"]) for v in ("coinbase", "kraken", "bitstamp")]
for p in procs:
    p.wait()
from exlat.normalize.build import build  # noqa: E402

build(RUN)
import pandas as pd  # noqa: E402

m = pd.read_parquet(f"data/parquet/{RUN}/msgs.parquet")
print("\nmessages per venue/channel/kind (20 s):")
print(m.groupby(["venue", "channel", "kind"]).size().to_string())
c = pd.read_parquet(f"data/parquet/{RUN}/conns.parquet")
print("\nconnections:")
print(c[["c", "venue", "rip", "tls", "cipher"]].to_string(index=False))
f = f"data/parquet/{RUN}/conn_fail.parquet"
if os.path.exists(f) and len(pd.read_parquet(f)):
    print("\nCONNECT FAILURES:\n", pd.read_parquet(f).to_string())
errs = m[m.kind.str.contains("error", case=False, na=False)]
if len(errs):
    print("\nERROR MESSAGES PRESENT - check subscriptions")
print(json.dumps({"run": RUN, "venues_seen": sorted(m.venue.unique())}))
