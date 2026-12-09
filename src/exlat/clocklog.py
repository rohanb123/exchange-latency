"""Log chrony tracking state every N seconds (local clock quality vs UTC)."""
from __future__ import annotations

import gzip
import json
import os
import shutil
import signal
import subprocess
import time

from .timeutil import now_mono_ns, now_real_ns

# `chronyc -c tracking` CSV order (chrony 4.x):
CHRONY_FIELDS = ["ref_id", "ref_name", "stratum", "ref_time", "sys_offset_s", "last_offset_s", "rms_offset_s",
                 "freq_ppm", "resid_freq_ppm", "skew_ppm", "root_delay_s", "root_dispersion_s",
                 "update_interval_s", "leap_status"]


def parse_chrony_csv(line: str) -> dict:
    parts = line.strip().split(",")
    d = dict(zip(CHRONY_FIELDS, parts))
    for k in CHRONY_FIELDS[2:13]:
        if k in d:
            try:
                d[k] = float(d[k])
            except ValueError:
                pass
    if "stratum" in d and isinstance(d["stratum"], float):
        d["stratum"] = int(d["stratum"])
    return d


def main_clocklog(run_id: str, duration: float, every_s: float = 10.0, data_dir: str = "data") -> int:
    out = os.path.join(data_dir, "raw", run_id, "clock.jsonl.gz")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    have = shutil.which("chronyc")
    stop = {"v": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.__setitem__("v", True))
    signal.signal(signal.SIGINT, lambda *_: stop.__setitem__("v", True))
    end = time.monotonic() + duration
    with gzip.open(out, "wt") as f:
        while not stop["v"] and time.monotonic() < end:
            tr, tm = now_real_ns(), now_mono_ns()
            if have:
                try:
                    line = subprocess.run(["chronyc", "-c", "tracking"], capture_output=True, text=True, timeout=5).stdout
                    rec = {"k": "chrony", "tr": tr, "tm": tm, "raw": line.strip(), **parse_chrony_csv(line)}
                except Exception as e:  # noqa: BLE001
                    rec = {"k": "chrony_err", "tr": tr, "tm": tm, "err": repr(e)}
            else:
                rec = {"k": "chrony_missing", "tr": tr, "tm": tm}
            f.write(json.dumps(rec) + "\n")
            f.flush()
            time.sleep(every_s)
    return 0
