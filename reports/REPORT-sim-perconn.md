# exchange-latency findings: run `sim-perconn`

Window: 2026-12-09 09:54:45 to 10:15:45 UTC (0.35 h). Host: n/a, kernel n/a, iface n/a (GRO n/a).

## 1. Summary

- **Timer:** sim `book` is published on a fixed 50.000 ms timer (Rayleigh R=1.00, 24 connections; per-connection (independent phase per connection)).
- **Fan-out (sim):** subscribe order matters (permutation p=<1e-4); first subscriber wins 100% of messages; consistent within-block delivery order (Kendall W median 0.99); median first-to-last spread 200 us.
- **Trade vs book (sim `book`):** book trails the trade by 24.6 ms on average (95% CI [24.5, 24.8]), 0.99x T/2, KS D=0.017: supported: lag ~ Uniform(0,T).
- **Timestamp error:** Python sees each read 178 us (median) / 1167 us (p99) after the kernel; 100.00% of reads aligned to TLS records without decryption.

## 2. Ground-truth check (simulated exchange)

The simulator's parameters are sealed in `truth.json` and are never read by the analysis code; this table is the only place they meet.

| mechanism | truth (hidden) | inferred blind |
|---|---|---|
| book batch period | 50.0 ms | 50.0000 ms (timer) |
| book timer scope | per-connection (random phase per subscriber) | per-connection (independent phase per connection) (phase R across conns 0.12) |
| trades | event-driven (Poisson) | event_driven_or_aperiodic |
| fan-out order | subscription order (first subscriber served first) | subscribe order matters; first subscriber wins 99.9% |
| gap between subscribers | >= 40.0 us (busy-wait) + send cost | median 89.1 us |
| trade->book lag | Uniform(0, 50.0 ms) | mean 24.64 ms, KS D 0.017 |

## 3. Data and capture quality

| venue | messages | connections | in-block reconnects | TLS |
|---|---|---|---|---|
| sim | 99,270 | 44 | 0 | TLSv1.3 |

Writer queue drops (max over run): 0.

pcap alignment per connection (reads matched to TLS records; RTT from SYN/SYN-ACK):

| conn | venue | match rate | RTT (us) | invisible records at start |
|---|---|---|---|---|
| sm-0001 | sim | 1.0000 | 13.3 | 6 |
| sm-0002 | sim | 1.0000 | 12.2 | 6 |
| sm-0003 | sim | 1.0000 | 8.5 | 6 |
| sm-0004 | sim | 1.0000 | 88.6 | 6 |
| sm-0005 | sim | 1.0000 | 19.6 | 6 |
| sm-0006 | sim | 1.0000 | 26.6 | 6 |
| sm-0007 | sim | 1.0000 | 11.8 | 6 |
| sm-0008 | sim | 1.0000 | 12.4 | 6 |
| sm-0009 | sim | 1.0000 | 13.2 | 6 |
| sm-0010 | sim | 1.0000 | 12.8 | 6 |
| sm-0011 | sim | 1.0000 | 15.6 | 6 |
| sm-0012 | sim | 1.0000 | 11.9 | 6 |
| sm-0013 | sim | 1.0000 | 18.4 | 6 |
| sm-0014 | sim | 1.0000 | 18.1 | 6 |
| sm-0015 | sim | 1.0000 | 12.6 | 6 |
| sm-0016 | sim | 1.0000 | 11.5 | 6 |
| sm-0017 | sim | 1.0000 | 13.7 | 6 |
| sm-0018 | sim | 1.0000 | 17.5 | 6 |
| sm-0019 | sim | 1.0000 | 21.3 | 6 |
| sm-0020 | sim | 1.0000 | 12.5 | 6 |
| sm-0021 | sim | 1.0000 | 19.4 | 6 |
| sm-0022 | sim | 1.0000 | 15.9 | 6 |
| sm-0023 | sim | 1.0000 | 17.0 | 6 |
| sm-0024 | sim | 1.0000 | 13.7 | 6 |

tcpdump: `tcpdump: listening on lo, link-type EN10MB (Ethernet), snapshot length 262144 bytes 198923 packets captured 397846 packets received by filter 0 packets dropped by kernel`

## 4. Clocks and timestamp quality

V1, application vs kernel timestamps over 98,876 reads: p1 61, p50 178, p90 331, p99 1167, p99.9 6758 us. Every later timing result uses kernel timestamps where available.

![app vs kernel](reports/figures/sim-perconn/v1_app_minus_kernel_ccdf.png)

## 5. Hidden batch timers (H1)

Method, per connection (venues may batch per subscriber, so connections are never merged): 1 ms count series, Welch-averaged periodogram, max-ratio test (peak over median-smoothed spectrum) calibrated against a simulated null of the max ratio under a flat spectrum; refine the period by maximizing Rayleigh phase concentration; Poisson surrogates with the same rate and N as a false-positive check. Timer scope: on the common period, each connection's epoch-anchored phase is compared; identical phases mean one shared timer, scattered phases mean a timer per connection.

| venue | stream | time domain | conns | msgs | verdict | period (ms, median) | period IQR | Rayleigh R | comb frac | timer scope | phase R across conns | p (sim. null, median) | surrogate FP |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| sim | book | recv | 24 | 41,099 | timer (100% of conns) | 50.000 | [50.000, 50.000] | 1.00 | 0.99 | per-connection (independent phase per connection) | 0.12 | 0.001 | 0.02 |
| sim | book | exch | 24 | 41,099 | timer (100% of conns) | 50.000 | [50.000, 50.000] | 1.00 | 0.99 | per-connection (independent phase per connection) | 0.12 | 0.001 | n/a |
| sim | trade | recv | 6 | 3,030 | event_driven_or_aperiodic (100% of conns) | n/a | n/a | n/a | n/a |  | n/a | 0.49 | 0.00 |
| sim | trade | exch | 6 | 3,030 | event_driven_or_aperiodic (100% of conns) | n/a | n/a | n/a | n/a |  | n/a | 0.5 | n/a |
| sim | heartbeat | recv | 0 | 4,894 | insufficient_data | n/a | n/a | n/a | n/a |  | n/a | n/a | n/a |

![periodograms](reports/figures/sim-perconn/h1_periodograms.png)
![phase by connection](reports/figures/sim-perconn/h1_phase_by_connection.png)

## 6. Trade vs order-book lag on one connection (H3)

| venue | book stream | trades | T (ms) | mean lag (ms) | 95% CI | median | KS D vs U(0,T) | book first frac | verdict |
|---|---|---|---|---|---|---|---|---|---|
| sim | book | 19,608 | 50.00 | 24.64 | [24.45, 24.83] | 24.47 | 0.017 | 0.000 | supported: lag ~ Uniform(0,T) |

![trade to book lag](reports/figures/sim-perconn/h3_trade_to_book_lag.png)

## 7. Fan-out race experiment

Design: K identical connections per venue. Every block, all connections are closed and reopened in a fresh random order (seeded, logged). For each message seen once on every connection, the arrival order across connections is ranked using kernel (pcap) timestamps. F1 tests whether subscribe order predicts arrival order (permutation test over blocks); F2 tests whether the order is consistent within a block (Kendall's W).

| venue | ts | blocks | messages | rho(sub order, arrival) | perm p | win share by sub order | Kendall W | blocks w/ order | gap 1st-2nd (us) | spread (us) | app/kernel winner agree |
|---|---|---|---|---|---|---|---|---|---|---|---|
| sim | kernel | 11 | 5,502 | 1.00 | <1e-4 | 100% / 0% / 0% / 0% | 0.99 | 11/11 | 89.1 | 200.4 | 0.982 |

![win share](reports/figures/sim-perconn/fanout_winshare_by_subscribe_order.png)
![ranks](reports/figures/sim-perconn/fanout_rank_by_block.png)
![spread](reports/figures/sim-perconn/fanout_spread_ccdf.png)

## 8. Feed integrity (H5)

Payload sharing compares message bytes across connections that were alive at the same time. Event-driven streams (trades) should match 100%; a lower share on book streams means the venue builds each subscriber's batches separately (per-connection batching), not that data was lost. Loss is measured by trade-id gaps and checksums.

- **sim**: payloads identical on every concurrent connection: book 0.0% of 60,276, trade 100.0% of 3,973; closes: conn_lost 44

## 10. Limitations

- One vantage point and one capture window; nothing here claims the behavior is stable over time or from elsewhere.
- Several venues terminate TCP/TLS at a CDN edge, so transport-level findings (RTT, fan-out spacing) describe the edge as much as the exchange.
- Kernel timestamps come from the capture point (pcap), not the NIC; GRO state is recorded above.
- Absolute one-way latency needs the venue's clock: only Kraken exposes a sub-ms clock (ping/pong); other comparisons stay in the receive-time domain on one local clock.
- The ground-truth simulator runs on the same host as the client, so its absolute gaps include local send cost; it validates detection and ordering, not microsecond magnitudes.
