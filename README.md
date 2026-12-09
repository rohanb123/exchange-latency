# exchange-latency

Reverse engineering how exchanges deliver market data, using only what a client can observe from the outside.

An exchange's market-data feed is a black box: the docs explain how to connect, not how delivery actually works. This project records live public feeds with nanosecond timestamps and raw packet captures, then uses designed experiments and statistical tests to infer the hidden mechanics:

- **Hidden batch timers**: which streams publish on a fixed internal clock, with what period, and whether that clock is anchored to wall time.
- **Fan-out races**: open several identical connections, randomize the order they subscribe, and measure which one receives each message first, and why.
- **Trade vs. book lag**: on a single connection (same network path), how long the order-book update trails the trade that caused it.
- **Timestamp validation**: align application socket reads to TLS records in a pcap, without decrypting, to measure how much error the software adds to every timestamp.
- **Ground truth**: a local simulated exchange with secret mechanics, used to prove the pipeline recovers them blind.

Public crypto venues (Coinbase, Kraken, Bitstamp; BTC-USD) serve as the test bed because they are real exchanges with free, real-time public feeds. The methods apply to any venue.

> Work in progress. Results and the full write-up will be added after the capture run.

## Running it

Recommended host: a Linux VM in AWS us-east-1 (Ubuntu 24.04, t3.large, 30 GB disk). A 4-hour pcap is several GB.

```bash
git clone <this repo> && cd exchange-latency
scripts/setup_vm.sh                                   # tcpdump, chrony (Amazon Time Sync), venv, GRO off, tests
.venv/bin/python scripts/probe_endpoints.py           # 20 s live check of every venue/channel
tmux new -s cap                                       # so the capture survives a dropped SSH session
scripts/run_capture.sh pilot-1 600                    # 10-minute pilot (asks for sudo for tcpdump)
.venv/bin/exlat all --run-id pilot-1                  # normalize -> pcap alignment -> analyses -> report
scripts/run_capture.sh full-1 14400                   # the 4-hour capture
.venv/bin/exlat all --run-id full-1
.venv/bin/exlat simulate --run-id sim-1 --duration 1260   # ground-truth experiment (local, needs sudo for tcpdump)
```

Reports land in `reports/REPORT-<run>.md` with figures in `reports/figures/<run>/`. Raw data stays in `data/` (gitignored).

## Layout

```
src/exlat/
  wsframe.py        hand-written RFC 6455 client framing (exact wire-byte accounting)
  capture/          asyncio capture: per-read stamping, writer thread, fan-out block schedule
  normalize/        per-venue parsers, L2 book, Kraken CRC32 checksum, Parquet tables
  pcapx/            pcap reader, streaming TCP reassembly, TLS record parsing, read<->record alignment
  analysis/         timers (H1), trade->book lag (H3), fan-out race, timestamp error (V1), integrity, lead-lag
  simserver.py      ground-truth exchange with hidden mechanics
  report.py         REPORT.md generator (every number computed from data)
config/analysis.json  pre-registered thresholds and seeds
```

## License

MIT
