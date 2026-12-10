# How do exchanges actually deliver market data? Inferring hidden feed mechanics from the outside

Rohan Bharti, December 2026

## Summary

Exchange documentation tells a client how to connect. It does not say when a message is actually sent, whether updates sit in a batch timer first, or which of several identical connections is served first. This project infers those mechanics from outside, using only what a client can observe. It records live public feeds with per-read timestamps and a full packet capture, runs a designed experiment with parallel connections, and tests explicit hypotheses with calibrated statistics. A simulated exchange with secret settings shows the pipeline recovers known mechanics blind before it is pointed at real venues.

The test bed is three public crypto venues (Coinbase, Kraken, Bitstamp; BTC-USD), chosen because their real-time feeds are free. The methods do not depend on crypto.

**Headline results from an 8-hour capture (26.2 M packets, 0 kernel drops, 100% of 9.6 M socket reads aligned to TLS records):**

1. **Bitstamp's diff order book is published on an undocumented ~326.0 ms timer, run separately for each connection.** The period is the same on all 24 connections tested (IQR 325.8 to 326.1 ms), but the phases are scattered (cross-connection R = 0.08). As a timer predicts, the delay from a trade to the book update reflecting it is Uniform(0, 326 ms): mean 161.6 ms = 0.99 × T/2, KS D = 0.022.
2. **Coinbase builds order-book batches per connection.** Only 0.2% of book payloads are byte-identical across simultaneous connections, while trades are 100% identical. Book arrivals sit on a 10 ms grid whose phase differs per connection. The trade-to-book lag is not Uniform(0, 10 ms), though (mean 25 ms, flat out past 20 ms), so the effective coalescing window is longer than the 10 ms send grid. One explanation that fits is a ~50 ms window, but this is not established.
3. **Heartbeats reveal two different timer designs.** Coinbase's heartbeat is a single wall-clock-anchored timer: 999.999 ms, the same phase on every connection (R = 1.00). Kraken's runs at 1005.2 ms with an independent phase per connection, the signature of a per-connection "sleep 1 s, then do the work" loop that drifts.
4. **On real venues, subscribe order does not decide who is served first.** Across 32 randomized blocks per venue, permutation p = 0.43 / 0.52 / 0.70. Within a block, though, the order is consistent (Kendall's W = 0.37 / 0.26 / 0.73), so each connection gets a sticky position that is re-drawn on reconnect. For Coinbase, the per-connection timer phase in (2) is a natural cause. The first-to-last spread across 4 connections is 8.5 ms (Coinbase), 14.4 ms (Kraken) and 3.5 ms (Bitstamp): reconnecting to roll a better position is worth milliseconds.
5. **Application timestamps carry measurable error.** Python sees each read 105 µs after the kernel (median), 837 µs at p99 and 3.3 ms at p99.9. Every timing result above uses kernel timestamps instead.
6. **Cross-venue "lead" is mostly where you stand.** Coinbase shows large moves first (67% vs Kraken, 80% vs Bitstamp), but its data also arrives ~44 ms sooner from this vantage point (Ohio, through a Cloudflare edge about 1 ms away). Kraken's origin is far away: ping RTT is 89 ms. Bitstamp adds its 326 ms batch on top. A lead-lag number without a latency decomposition is mostly a statement about geography.

## Methods (the transferable part)

### 1. Measurement you can trust before you measure anything else

- **Two clocks per read.** Each socket read is stamped with CLOCK_REALTIME and CLOCK_MONOTONIC_RAW before any parsing. The WebSocket client is hand-written (RFC 6455) so every wire byte is accounted for.
- **Kernel timestamps without decryption.** tcpdump records every packet with nanosecond timestamps. A streaming TCP reassembler feeds a TLS record-header parser. Each application read consumes a whole number of TLS records, and both sequences are ordered and byte-exact, so cumulative plaintext sizes (record length minus AEAD overhead: 17 bytes for TLS 1.3, chosen by search for TLS 1.2) align them exactly. Records the app never sees, such as handshake tickets, are skipped by local search. The result is a kernel arrival time for every read, with no keys involved.
- **Measured timestamp error.** App minus kernel time (V1) is the cost the software stack adds. The tail (p99.9 3.3 ms) is large enough to fake effects at the millisecond scale, which is why the analyses use kernel time.
- **Clock checks.** chrony against Amazon Time Sync (median |offset| 1.3 µs). Kraken's ping/pong carries server receive and send times, giving a four-timestamp NTP-style offset estimate. Its ±46 ms bound is reported honestly, because the path is long.
- **Integrity gates.** Trade-ID continuity (0 gaps in 4.2 M Coinbase and 312 k Kraken trades), Kraken's book CRC32 (13.7 M ok, 0 bad), writer-queue drops (0), kernel drops (0).

### 2. Detecting hidden batch timers (H1)

The test runs on each connection separately, never on merged connections, because a venue that batches per subscriber produces a different timer phase on each socket. Merging them smears the signal.

- Bin arrivals at 1 ms, compute a Welch-averaged periodogram, and take the maximum ratio of the spectrum to its median-smoothed level.
- **Calibrate the significance by simulation.** The closed-form Gamma/Bonferroni p-value turned out anti-conservative: 3.5 to 7.5% false positives at α = 0.01 on Poisson data. It was replaced with a simulated null of the max ratio under the same Welch and smoothing settings. Measured false-positive rates are now 0.5 to 2%, and every stream is also checked against Poisson surrogates with matched rate and count.
- Refine the period by maximizing Rayleigh phase concentration.
- **Timer scope:** with a common period, compare each connection's epoch-anchored phase. Stacked phases mean one shared timer; scattered phases mean a timer per connection.

### 3. Confirming a timer with a causal prediction (H3)

If book updates wait for a timer of period T while trades are sent immediately, then on one connection (same path, same clock) the delay from a trade to its book update is Uniform(0, T). This is a sharp, falsifiable prediction. Bitstamp passes it (KS D = 0.022) and Coinbase fails it, which is how we know Coinbase's 10 ms grid is not the whole story.

### 4. Designed fan-out race experiment

- K = 4 identical connections per venue. Every 15 minutes, all are closed and reopened in a seeded random order, at a rate-limited one connection per second, against an edge IP picked at random from DNS.
- For every message seen on all four connections, rank the arrivals by kernel timestamp.
- **F1:** does subscribe order predict arrival rank? Tested with a permutation test over blocks, the unit of randomization.
- **F2:** is the order consistent within a block? Measured with Kendall's W.
- **F3:** does the edge IP explain rank?
- Plus first-to-last spread, and agreement between app-time and kernel-time winners.

### 5. Ground truth: proving the pipeline works before believing it

`exlat simulate` runs a local TLS WebSocket exchange with secret settings: book timer period, timer scope (shared or per connection), fan-out order (by subscription, random, or reverse) and inter-subscriber gap. The truth is sealed in a file that only the report generator reads, after the analysis. Results:

| hidden mechanism | truth | recovered blind |
|---|---|---|
| book timer | 73 ms / 41 ms / 50 ms | 73.000 / 41.000 / 50.000 ms |
| timer scope | shared / per-connection | shared (R = 1.00) / per-connection (R = 0.12) |
| fan-out order | first subscriber first | first subscriber wins 100% (99.9%), p < 1e-4 |
| fan-out control | random per message | 25% each, p = 0.24 (no false positive) |
| trade-to-book lag | Uniform(0, T) | KS D 0.017 to 0.025 |
| per-connection batching | per-connection timer | 0% of book payloads identical across connections |

The per-connection simulation reproduces the Coinbase signature (0% identical book payloads, scattered phases), which is what makes that reading of the live data credible.

## Detailed results (run `full-1`)

The full auto-generated report is [`reports/REPORT-full-1.md`](reports/REPORT-full-1.md). Setup: AWS us-east-2 (Ohio), t3.large, GRO off, 2026-12-09 09:54 to 17:54 UTC.

**Latency from exchange timestamp to receipt** (raw p50, includes clock offset): Coinbase 15 to 18 ms, Kraken 59 to 63 ms, Bitstamp 54 to 70 ms. TLS terminates at a CDN edge about 0.8 to 1.8 ms RTT away for Coinbase and Kraken. Bitstamp's endpoints are AWS Frankfurt IPs.

**Timers:**

| venue | stream | verdict | period | scope |
|---|---|---|---|---|
| Bitstamp | book_diff | timer, confirmed by H3 | 325.998 ms | per connection |
| Bitstamp | book_snapshot | periodic component | 200 ms | shared phase |
| Coinbase | level2 book | timer grid; H3 rejects a simple 10 ms batch | 10.000 ms | per connection |
| Coinbase | heartbeat | timer | 999.999 ms | shared, wall-clock anchored |
| Kraken | heartbeat | timer | 1005.2 ms | per connection (drifting loop) |
| Kraken | book, trade, ticker | event-driven | n/a | n/a |
| all | trades | event-driven | n/a | n/a |

**Fan-out race:**

| venue | perm p (subscribe order) | Kendall W | median spread across 4 conns |
|---|---|---|---|
| Coinbase | 0.43 | 0.37 | 8.5 ms |
| Kraken | 0.52 | 0.26 | 14.4 ms |
| Bitstamp | 0.70 | 0.73 | 3.5 ms |

**Payload sharing across concurrent connections:**
- Coinbase: trades 100%, book 0.2%, ticker 0.0%. The ticker's best-bid/ask fields are apparently filled in at send time per connection.
- Kraken: book 100%, ticker 99.5%.
- Bitstamp: 100% on every channel.

## Limitations

- One vantage point and one 8-hour window. Nothing here claims the behavior is stable over time or looks the same from elsewhere.
- Coinbase and Kraken terminate TCP/TLS at Cloudflare. Transport-level numbers (RTT, fan-out spacing) describe the edge as much as the exchange.
- Kernel timestamps come from the capture point (pcap), not NIC hardware.
- Only Kraken exposes a server clock. Other absolute latencies include an unknown clock offset, so comparisons across venues stay in one local receive-time domain.
- The Coinbase coalescing window is an open question. The 10 ms grid is solid, but what sets the longer trade-to-book delay is not determined.

## Next experiments

- Coinbase: condition the trade-to-book lag on the connection's 10 ms phase, and test whether the fan-out winner is predicted by timer phase.
- Repeat from a second region to separate edge effects from exchange effects.
- Measure how timer phase is assigned at connect time: is it random, or tied to connect time modulo T? If it is predictable, reconnect timing becomes a strategy.

## Reproducing

See [README.md](README.md). Analysis thresholds and seeds are pre-registered in `config/analysis.json`. Raw data (an 18 GB pcap per 8 hours) is not in the repo.
