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

## Quick start

```bash
scripts/setup_vm.sh                          # Ubuntu 24.04: tcpdump, chrony, venv, tests
scripts/run_capture.sh pilot-1 600           # 10-minute pilot (tcpdump needs sudo)
exlat all --run-id pilot-1                   # normalize -> pcap alignment -> analyses -> report
exlat simulate --run-id sim-1 --duration 1800  # ground-truth experiment
```

## License

MIT
