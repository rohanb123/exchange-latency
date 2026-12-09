# exchange-latency findings: run `simtest`

Window: 2026-12-09 05:39:55 to 05:46:05 UTC (0.10 h). Host: n/a, kernel n/a, iface n/a (GRO n/a).

## 1. Summary

- **Timer:** sim `book` is published on a fixed 73.000 ms timer (Rayleigh R=1.00, n=4,373).
- **Fan-out (sim):** subscribe order matters (permutation p=0.0004); first subscriber wins 100% of messages; consistent within-block delivery order (Kendall W median 1.00); median first-to-last spread 210 us.
- **Trade vs book (sim `book`):** book trails the trade by 36.9 ms on average (95% CI [36.0, 37.8]), 1.01x T/2, KS D=0.020: supported: lag ~ Uniform(0,T).
- **Timestamp error:** Python sees each read 223 us (median) / 813 us (p99) after the kernel; 100.00% of reads aligned to TLS records without decryption.

## 2. Ground-truth check (simulated exchange)

The simulator's parameters are sealed in `truth.json` and are never read by the analysis code; this table is the only place they meet.

| mechanism | truth (hidden) | inferred blind |
|---|---|---|
| book batch period | 73.0 ms | 73.0000 ms (timer) |
| trades | event-driven (Poisson) | event_driven_or_aperiodic |
| fan-out order | subscription order (first subscriber served first) | subscribe order matters; first subscriber wins 100.0% |
| gap between subscribers | >= 40.0 us (busy-wait) + send cost | median 99.1 us |
| trade->book lag | Uniform(0, 73.0 ms) | mean 36.85 ms, KS D 0.020 |

## 3. Data and capture quality

| venue | messages | connections | in-block reconnects | TLS |
|---|---|---|---|---|
| sim | 24,467 | 16 | 0 | TLSv1.3 |

Writer queue drops (max over run): 0.

pcap alignment per connection (reads matched to TLS records; RTT from SYN/SYN-ACK):

| conn | venue | match rate | RTT (us) | invisible records at start |
|---|---|---|---|---|
| sm-0001 | sim | 1.0000 | 12.0 | 6 |
| sm-0002 | sim | 1.0000 | 19.2 | 6 |
| sm-0003 | sim | 1.0000 | 14.6 | 6 |
| sm-0004 | sim | 1.0000 | 12.2 | 6 |
| sm-0005 | sim | 1.0000 | 15.0 | 6 |
| sm-0006 | sim | 1.0000 | 13.7 | 6 |
| sm-0007 | sim | 1.0000 | 17.7 | 6 |
| sm-0008 | sim | 1.0000 | 13.9 | 6 |
| sm-0009 | sim | 1.0000 | 13.5 | 6 |
| sm-0010 | sim | 1.0000 | 15.0 | 6 |
| sm-0011 | sim | 1.0000 | 13.8 | 6 |
| sm-0012 | sim | 1.0000 | 13.1 | 6 |
| sm-0013 | sim | 1.0000 | 13.6 | 6 |
| sm-0014 | sim | 1.0000 | 16.0 | 6 |
| sm-0015 | sim | 1.0000 | 18.2 | 6 |
| sm-0016 | sim | 1.0000 | 15.2 | 6 |

tcpdump: `tcpdump: listening on lo, link-type EN10MB (Ethernet), snapshot length 262144 bytes 49154 packets captured 98308 packets received by filter 0 packets dropped by kernel`

## 4. Clocks and timestamp quality

V1, application vs kernel timestamps over 24,385 reads: p1 47, p50 223, p90 455, p99 813, p99.9 4818 us. Every later timing result uses kernel timestamps where available.

![app vs kernel](reports/figures/simtest/v1_app_minus_kernel_ccdf.png)

## 5. Hidden batch timers (H1)

Method: 1 ms count series, Welch-averaged periodogram, max-ratio test with Bonferroni over all frequencies; refine the period by maximizing the Rayleigh phase concentration; Poisson surrogates with the same rate and N as a false-positive check.

| venue | stream | time domain | n | verdict | period (ms) | Rayleigh R | comb frac | phase drift (ms) | p (Bonf.) | surrogate FP |
|---|---|---|---|---|---|---|---|---|---|---|
| sim | book | recv | 4,373 | timer | 73.000 | 1.00 | 0.99 | n/a | <1e-4 | 0.02 |
| sim | book | exch | 4,373 | timer | 73.000 | 1.00 | 1.00 | n/a | <1e-4 | n/a |
| sim | trade | recv | 1,471 | event_driven_or_aperiodic | n/a | n/a | n/a | n/a | 0.66 | 0.04 |
| sim | trade | exch | 1,471 | event_driven_or_aperiodic | n/a | n/a | n/a | n/a | 1 | n/a |
| sim | heartbeat | recv | 364 | insufficient_data | n/a | n/a | n/a | n/a | n/a | n/a |
| sim | heartbeat | exch | 364 | insufficient_data | n/a | n/a | n/a | n/a | n/a | n/a |

![periodograms](reports/figures/simtest/h1_periodograms.png)
![phase](reports/figures/simtest/h1_phase_by_block.png)

## 6. Trade vs order-book lag on one connection (H3)

| venue | book stream | trades | T (ms) | mean lag (ms) | 95% CI | median | KS D vs U(0,T) | book first frac | verdict |
|---|---|---|---|---|---|---|---|---|---|
| sim | book | 5,795 | 73.00 | 36.85 | [36.01, 37.79] | 37.00 | 0.020 | 0.000 | supported: lag ~ Uniform(0,T) |

![trade to book lag](reports/figures/simtest/h3_trade_to_book_lag.png)

## 7. Fan-out race experiment

Design: K identical connections per venue. Every block, all connections are closed and reopened in a fresh random order (seeded, logged). For each message seen once on every connection, the arrival order across connections is ranked using kernel (pcap) timestamps. F1 tests whether subscribe order predicts arrival order (permutation test over blocks); F2 tests whether the order is consistent within a block (Kendall's W).

| venue | ts | blocks | messages | rho(sub order, arrival) | perm p | win share by sub order | Kendall W | blocks w/ order | gap 1st-2nd (us) | spread (us) | app/kernel winner agree |
|---|---|---|---|---|---|---|---|---|---|---|---|
| sim | kernel | 3 | 5,482 | 1.00 | 0.0004 | 100% / 0% / 0% / 0% | 1.00 | 3/3 | 99.1 | 210.2 | 0.994 |

![win share](reports/figures/simtest/fanout_winshare_by_subscribe_order.png)
![ranks](reports/figures/simtest/fanout_rank_by_block.png)
![spread](reports/figures/simtest/fanout_spread_ccdf.png)

## 10. Limitations

- One vantage point and one capture window; nothing here claims the behavior is stable over time or from elsewhere.
- Several venues terminate TCP/TLS at a CDN edge, so transport-level findings (RTT, fan-out spacing) describe the edge as much as the exchange.
- Kernel timestamps come from the capture point (pcap), not the NIC; GRO state is recorded above.
- Absolute one-way latency needs the venue's clock: only Kraken exposes a sub-ms clock (ping/pong); other comparisons stay in the receive-time domain on one local clock.
- The ground-truth simulator runs on the same host as the client, so its absolute gaps include local send cost; it validates detection and ordering, not microsecond magnitudes.
