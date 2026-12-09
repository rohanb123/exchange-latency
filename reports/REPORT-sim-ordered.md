# exchange-latency findings: run `sim-ordered`

Window: 2026-12-09 05:56:14 to 06:17:14 UTC (0.35 h). Host: n/a, kernel n/a, iface n/a (GRO n/a).

## 1. Summary

- **Timer:** sim `book` is published on a fixed 73.000 ms timer (Rayleigh R=1.00, 24 connections; shared (same phase on every connection)).
- **Fan-out (sim):** subscribe order matters (permutation p=<1e-4); first subscriber wins 100% of messages; consistent within-block delivery order (Kendall W median 1.00); median first-to-last spread 211 us.
- **Trade vs book (sim `book`):** book trails the trade by 36.8 ms on average (95% CI [36.1, 37.5]), 1.01x T/2, KS D=0.018: supported: lag ~ Uniform(0,T).
- **Timestamp error:** Python sees each read 230 us (median) / 859 us (p99) after the kernel; 100.00% of reads aligned to TLS records without decryption.

## 2. Ground-truth check (simulated exchange)

The simulator's parameters are sealed in `truth.json` and are never read by the analysis code; this table is the only place they meet.

| mechanism | truth (hidden) | inferred blind |
|---|---|---|
| book batch period | 73.0 ms | 73.0000 ms (timer) |
| trades | event-driven (Poisson) | event_driven_or_aperiodic |
| fan-out order | subscription order (first subscriber served first) | subscribe order matters; first subscriber wins 100.0% |
| gap between subscribers | >= 40.0 us (busy-wait) + send cost | median 99.3 us |
| trade->book lag | Uniform(0, 73.0 ms) | mean 36.79 ms, KS D 0.018 |

## 3. Data and capture quality

| venue | messages | connections | in-block reconnects | TLS |
|---|---|---|---|---|
| sim | 83,340 | 44 | 0 | TLSv1.3 |

Writer queue drops (max over run): 0.

pcap alignment per connection (reads matched to TLS records; RTT from SYN/SYN-ACK):

| conn | venue | match rate | RTT (us) | invisible records at start |
|---|---|---|---|---|
| sm-0001 | sim | 1.0000 | 18.5 | 6 |
| sm-0002 | sim | 1.0000 | 15.6 | 6 |
| sm-0003 | sim | 1.0000 | 18.7 | 6 |
| sm-0004 | sim | 1.0000 | 11.8 | 6 |
| sm-0005 | sim | 1.0000 | 14.5 | 6 |
| sm-0006 | sim | 1.0000 | 14.7 | 6 |
| sm-0007 | sim | 1.0000 | 14.9 | 6 |
| sm-0008 | sim | 1.0000 | 68.2 | 6 |
| sm-0009 | sim | 1.0000 | 14.7 | 6 |
| sm-0010 | sim | 1.0000 | 22.6 | 6 |
| sm-0011 | sim | 1.0000 | 18.8 | 6 |
| sm-0012 | sim | 1.0000 | 14.7 | 6 |
| sm-0013 | sim | 1.0000 | 21.1 | 6 |
| sm-0014 | sim | 1.0000 | 18.7 | 6 |
| sm-0015 | sim | 1.0000 | 15.8 | 6 |
| sm-0016 | sim | 1.0000 | 15.4 | 6 |
| sm-0017 | sim | 1.0000 | 17.7 | 6 |
| sm-0018 | sim | 1.0000 | 11.6 | 6 |
| sm-0019 | sim | 1.0000 | 14.1 | 6 |
| sm-0020 | sim | 1.0000 | 15.9 | 6 |
| sm-0021 | sim | 1.0000 | 14.2 | 6 |
| sm-0022 | sim | 1.0000 | 13.5 | 6 |
| sm-0023 | sim | 1.0000 | 13.7 | 6 |
| sm-0024 | sim | 1.0000 | 10.3 | 6 |

tcpdump: `tcpdump: listening on lo, link-type EN10MB (Ethernet), snapshot length 262144 bytes 167196 packets captured 334392 packets received by filter 0 packets dropped by kernel`

## 4. Clocks and timestamp quality

V1, application vs kernel timestamps over 83,099 reads: p1 49, p50 230, p90 468, p99 859, p99.9 3985 us. Every later timing result uses kernel timestamps where available.

![app vs kernel](reports/figures/sim-ordered/v1_app_minus_kernel_ccdf.png)

## 5. Hidden batch timers (H1)

Method, per connection (venues may batch per subscriber, so connections are never merged): 1 ms count series, Welch-averaged periodogram, max-ratio test (peak over median-smoothed spectrum) calibrated against a simulated null of the max ratio under a flat spectrum; refine the period by maximizing Rayleigh phase concentration; Poisson surrogates with the same rate and N as a false-positive check. Timer scope: on the common period, each connection's epoch-anchored phase is compared; identical phases mean one shared timer, scattered phases mean a timer per connection.

| venue | stream | time domain | conns | msgs | verdict | period (ms, median) | period IQR | Rayleigh R | comb frac | timer scope | phase R across conns | p (sim. null, median) | surrogate FP |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| sim | book | recv | 24 | 34,312 | timer (100% of conns) | 73.000 | [73.000, 73.000] | 1.00 | 0.99 | shared (same phase on every connection) | 1.00 | 0.001 | 0.00 |
| sim | book | exch | 24 | 34,312 | timer (100% of conns) | 73.000 | [73.000, 73.000] | 1.00 | 1.00 | shared (same phase on every connection) | 1.00 | 0.001 | n/a |
| sim | trade | recv | 11 | 5,570 | event_driven_or_aperiodic (100% of conns) | n/a | n/a | n/a | n/a |  | n/a | 0.39 | 0.00 |
| sim | trade | exch | 11 | 5,570 | event_driven_or_aperiodic (100% of conns) | n/a | n/a | n/a | n/a |  | n/a | 0.52 | n/a |
| sim | heartbeat | recv | 0 | 4,894 | insufficient_data | n/a | n/a | n/a | n/a |  | n/a | n/a | n/a |

![periodograms](reports/figures/sim-ordered/h1_periodograms.png)
![phase by connection](reports/figures/sim-ordered/h1_phase_by_connection.png)

## 6. Trade vs order-book lag on one connection (H3)

| venue | book stream | trades | T (ms) | mean lag (ms) | 95% CI | median | KS D vs U(0,T) | book first frac | verdict |
|---|---|---|---|---|---|---|---|---|---|
| sim | book | 19,520 | 73.00 | 36.79 | [36.06, 37.47] | 37.58 | 0.018 | 0.000 | supported: lag ~ Uniform(0,T) |

![trade to book lag](reports/figures/sim-ordered/h3_trade_to_book_lag.png)

## 7. Fan-out race experiment

Design: K identical connections per venue. Every block, all connections are closed and reopened in a fresh random order (seeded, logged). For each message seen once on every connection, the arrival order across connections is ranked using kernel (pcap) timestamps. F1 tests whether subscribe order predicts arrival order (permutation test over blocks); F2 tests whether the order is consistent within a block (Kendall's W).

| venue | ts | blocks | messages | rho(sub order, arrival) | perm p | win share by sub order | Kendall W | blocks w/ order | gap 1st-2nd (us) | spread (us) | app/kernel winner agree |
|---|---|---|---|---|---|---|---|---|---|---|---|
| sim | kernel | 11 | 18,715 | 1.00 | <1e-4 | 100% / 0% / 0% / 0% | 1.00 | 11/11 | 99.3 | 210.9 | 0.993 |

![win share](reports/figures/sim-ordered/fanout_winshare_by_subscribe_order.png)
![ranks](reports/figures/sim-ordered/fanout_rank_by_block.png)
![spread](reports/figures/sim-ordered/fanout_spread_ccdf.png)

## 8. Feed integrity (H5)

Payload sharing compares message bytes across connections that were alive at the same time. Event-driven streams (trades) should match 100%; a lower share on book streams means the venue builds each subscriber's batches separately (per-connection batching), not that data was lost. Loss is measured by trade-id gaps and checksums.

- **sim**: payloads identical on every concurrent connection: book 100.0% of 11,886, trade 100.0% of 3,929; closes: conn_lost 44

## 10. Limitations

- One vantage point and one capture window; nothing here claims the behavior is stable over time or from elsewhere.
- Several venues terminate TCP/TLS at a CDN edge, so transport-level findings (RTT, fan-out spacing) describe the edge as much as the exchange.
- Kernel timestamps come from the capture point (pcap), not the NIC; GRO state is recorded above.
- Absolute one-way latency needs the venue's clock: only Kraken exposes a sub-ms clock (ping/pong); other comparisons stay in the receive-time domain on one local clock.
- The ground-truth simulator runs on the same host as the client, so its absolute gaps include local send cost; it validates detection and ordering, not microsecond magnitudes.
