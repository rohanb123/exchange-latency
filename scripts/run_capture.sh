#!/usr/bin/env bash
# Usage: [BLOCK=900] scripts/run_capture.sh RUN_ID DURATION_S [IFACE]   (BLOCK = seconds per randomized fan-out block)
# Starts tcpdump (sudo), the chrony logger and one capture process per venue.
set -euo pipefail
RUN=${1:?run id}; DUR=${2:?duration seconds}
IFACE=${3:-$(ip route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if($i=="dev"){print $(i+1); exit}}')}
PY=${PY:-.venv/bin/python}
mkdir -p "data/raw/$RUN" "data/pcap"
PCAP="data/pcap/$RUN.pcap"

{
  echo "{"
  echo "\"run_id\": \"$RUN\", \"duration_s\": $DUR, \"iface\": \"$IFACE\","
  echo "\"start_utc\": \"$(date -u +%FT%T.%NZ)\", \"kernel\": \"$(uname -r)\","
  echo "\"cpu\": \"$(lscpu | awk -F: '/Model name/{gsub(/^ +/,"",$2); print $2; exit}')\","
  echo "\"gro\": \"$(ethtool -k "$IFACE" 2>/dev/null | awk '/generic-receive-offload/{print $2}')\","
  echo "\"clocksource\": \"$(cat /sys/devices/system/clocksource/clocksource0/current_clocksource 2>/dev/null)\","
  echo "\"git\": \"$(git rev-parse --short HEAD 2>/dev/null || echo none)\","
  echo "\"python\": \"$($PY -V 2>&1)\""
  echo "}"
} > "data/raw/$RUN/meta.json"

sudo tcpdump -i "$IFACE" -n -s 0 -B 16384 --time-stamp-precision=nano -w "$PCAP" 'tcp port 443' \
  2> "data/pcap/$RUN.tcpdump.log" &
TCPDUMP=$!
sleep 2

PIDS=()
$PY -m exlat.cli clocklog --run-id "$RUN" --duration "$DUR" & PIDS+=($!)
for V in coinbase kraken bitstamp; do
  $PY -m exlat.cli capture --venue "$V" --run-id "$RUN" --duration "$DUR" --block "${BLOCK:-900}" \
    > "data/raw/$RUN/$V.log" 2>&1 & PIDS+=($!)
done

cleanup() {
  echo "stopping..."
  for p in "${PIDS[@]}"; do kill -INT "$p" 2>/dev/null || true; done
  wait "${PIDS[@]}" 2>/dev/null || true
  sleep 3
  sudo kill -INT "$TCPDUMP" 2>/dev/null || true
  wait "$TCPDUMP" 2>/dev/null || true
  sudo chown "$(id -u):$(id -g)" "$PCAP" || true
  echo "{\"end_utc\": \"$(date -u +%FT%T.%NZ)\"}" > "data/raw/$RUN/meta_end.json"
  cat "data/pcap/$RUN.tcpdump.log"
  echo "done: data/raw/$RUN  $PCAP"
}
trap cleanup INT TERM
wait "${PIDS[@]:1}" || true
cleanup
trap - INT TERM
