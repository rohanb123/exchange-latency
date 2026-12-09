"""Run the ground-truth experiment: sim exchange + the real capture client (+ tcpdump on lo)."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time

from .capture.run import main_capture
from .capture.venues import sim_venue

PORT = 18443


def main_simulate(run_id: str, duration: float, data_dir: str = "data", block_s: float = 120.0,
                  server_args: list[str] | None = None) -> int:
    sim_dir = os.path.join(data_dir, "sim", run_id)
    raw_dir = os.path.join(data_dir, "raw", run_id)
    pcap_dir = os.path.join(data_dir, "pcap")
    for d in (sim_dir, raw_dir, pcap_dir):
        os.makedirs(d, exist_ok=True)
    cert, key = os.path.join(sim_dir, "cert.pem"), os.path.join(sim_dir, "key.pem")
    if not os.path.exists(cert):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                        "-nodes", "-days", "30", "-subj", "/CN=localhost", "-addext",
                        "subjectAltName=DNS:localhost,IP:127.0.0.1", "-keyout", key, "-out", cert],
                       check=True, capture_output=True)
    procs = []
    td = None
    if shutil.which("tcpdump"):
        cmd = ["tcpdump", "-i", "lo", "-n", "-s", "0", "-B", "16384", "--time-stamp-precision=nano",
               "-w", os.path.join(pcap_dir, f"{run_id}.pcap"), f"tcp port {PORT}"]
        if os.geteuid() != 0:
            cmd = ["sudo"] + cmd
        td = subprocess.Popen(cmd, stderr=open(os.path.join(pcap_dir, f"{run_id}.tcpdump.log"), "w"))
        time.sleep(1.5)
    srv = subprocess.Popen([sys.executable, "-m", "exlat.simserver", "--port", str(PORT), "--cert", cert,
                            "--key", key, "--truth", os.path.join(sim_dir, "truth.json")] + (server_args or []))
    procs.append(srv)
    time.sleep(1.0)
    try:
        main_capture(sim_venue(PORT, cert), run_id, duration, k=4, block_s=block_s, spacing_s=2.0, seed=20261209,
                     data_dir=data_dir)
    finally:
        srv.send_signal(signal.SIGINT)
        srv.wait(timeout=10)
        if td:
            time.sleep(1)
            td.send_signal(signal.SIGINT)
            td.wait(timeout=10)
    print(f"simulate: raw={raw_dir} truth={os.path.join(sim_dir, 'truth.json')} (sealed: not read by analysis)")
    return 0
