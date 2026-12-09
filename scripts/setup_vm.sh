#!/usr/bin/env bash
# One-time setup on a fresh Ubuntu 24.04 VM. Run from the repo root.
set -euo pipefail
sudo apt-get update -qq
sudo apt-get install -y -qq tcpdump chrony python3-venv python3-pip ethtool tmux git
sudo systemctl enable --now chrony
# AWS: use the Amazon Time Sync Service (link-local, PTP-backed on Nitro) as the preferred source
if curl -s -m 2 http://169.254.169.254/ >/dev/null 2>&1; then
  grep -q 169.254.169.123 /etc/chrony/chrony.conf || \
    echo "server 169.254.169.123 prefer iburst minpoll 4 maxpoll 4" | sudo tee -a /etc/chrony/chrony.conf
  sudo systemctl restart chrony
fi
IFACE=$(ip route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if($i=="dev"){print $(i+1); exit}}')
sudo ethtool -K "$IFACE" gro off lro off 2>/dev/null || echo "note: could not disable GRO/LRO on $IFACE"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e ".[dev]"
.venv/bin/python -m pytest -q
sleep 5; chronyc tracking
echo "setup ok (iface=$IFACE)"
