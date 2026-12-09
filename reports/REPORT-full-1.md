# exchange-latency findings: run `full-1`

Window: 2026-12-09 09:54:48 to 17:54:55 UTC (8.00 h). Host: Intel(R) Xeon(R) Platinum 8175M CPU @ 2.50GHz, kernel 7.0.0-1021-aws, iface ens5 (GRO off).

## 1. Summary

- **Timer:** coinbase `book` is published on a fixed 10.000 ms timer (Rayleigh R=0.75, 24 connections; per-connection (independent phase per connection)).
- **Timer:** coinbase `heartbeat` is published on a fixed 999.999 ms timer (Rayleigh R=1.00, 24 connections; shared (same phase on every connection)).
- **Timer:** kraken `heartbeat` is published on a fixed 1005.229 ms timer (Rayleigh R=0.74, 24 connections; per-connection (independent phase per connection)).
- **Timer:** bitstamp `book_diff` is published on a fixed 325.998 ms timer (Rayleigh R=0.74, 24 connections; per-connection (independent phase per connection)).
- **Fan-out (coinbase):** no evidence subscribe order matters (permutation p=0.43); first subscriber wins 23% of messages; weak but consistent order (Kendall W median 0.37); median first-to-last spread 8493 us.
- **Fan-out (kraken):** no evidence subscribe order matters (permutation p=0.52); first subscriber wins 26% of messages; weak but consistent order (Kendall W median 0.26); median first-to-last spread 14384 us.
- **Fan-out (bitstamp):** no evidence subscribe order matters (permutation p=0.7); first subscriber wins 28% of messages; consistent within-block delivery order (Kendall W median 0.73); median first-to-last spread 3539 us.
- **Trade vs book (coinbase `book`):** book trails the trade by 25.0 ms on average (95% CI [24.9, 25.2]), 5.01x T/2, KS D=0.408: refuted: lag not Uniform(0,T).
- **Trade vs book (bitstamp `book_diff`):** book trails the trade by 161.6 ms on average (95% CI [159.2, 163.7]), 0.99x T/2, KS D=0.022: supported: lag ~ Uniform(0,T).
- **Timestamp error:** Python sees each read 105 us (median) / 837 us (p99) after the kernel; 100.00% of reads aligned to TLS records without decryption.
- **Cross-venue races:** coinbase shows large moves first in 59% of 1184 events at this vantage point.

## 3. Data and capture quality

| venue | messages | connections | in-block reconnects | TLS |
|---|---|---|---|---|
| bitstamp | 1,703,555 | 136 | 4 | TLSv1.2 |
| coinbase | 10,509,966 | 133 | 1 | TLSv1.3 |
| kraken | 17,660,902 | 132 | 0 | TLSv1.3 |

Writer queue drops (max over run): 0.

pcap alignment per connection (reads matched to TLS records; RTT from SYN/SYN-ACK):

| conn | venue | match rate | RTT (us) | invisible records at start |
|---|---|---|---|---|
| cb-0001 | coinbase | 1.0000 | 869.9 | 2 |
| cb-0002 | coinbase | 1.0000 | 846.2 | 2 |
| cb-0003 | coinbase | 1.0000 | 913.5 | 2 |
| cb-0004 | coinbase | 1.0000 | 1,532.6 | 2 |
| cb-0005 | coinbase | 1.0000 | 1,283.6 | 2 |
| cb-0006 | coinbase | 1.0000 | 933.7 | 2 |
| cb-0007 | coinbase | 1.0000 | 1,592.1 | 2 |
| cb-0008 | coinbase | 1.0000 | 1,790.0 | 2 |
| cb-0009 | coinbase | 1.0000 | 813.2 | 2 |
| cb-0010 | coinbase | 1.0000 | 844.0 | 2 |
| cb-0011 | coinbase | 1.0000 | 1,529.1 | 2 |
| cb-0012 | coinbase | 1.0000 | 790.4 | 2 |
| cb-0013 | coinbase | 1.0000 | 1,515.5 | 2 |
| cb-0014 | coinbase | 1.0000 | 1,535.1 | 2 |
| cb-0015 | coinbase | 1.0000 | 918.6 | 2 |
| cb-0016 | coinbase | 1.0000 | 791.0 | 2 |
| cb-0017 | coinbase | 1.0000 | 1,444.1 | 2 |
| cb-0018 | coinbase | 1.0000 | 796.7 | 2 |
| cb-0019 | coinbase | 1.0000 | 996.3 | 2 |
| cb-0020 | coinbase | 1.0000 | 796.5 | 2 |
| cb-0021 | coinbase | 1.0000 | 814.2 | 2 |
| cb-0022 | coinbase | 1.0000 | 1,469.8 | 2 |
| cb-0023 | coinbase | 1.0000 | 1,498.6 | 2 |
| cb-0024 | coinbase | 1.0000 | 1,262.5 | 2 |

tcpdump: `tcpdump: listening on ens5, link-type EN10MB (Ethernet), snapshot length 262144 bytes 26198712 packets captured 26198712 packets received by filter 0 packets dropped by kernel`

## 4. Clocks and timestamp quality

chrony: stratum 4, |offset| median 1.3 us (max 676.0 us), root dispersion p99 0.435 ms, unsynced samples 0.

Kraken ping/pong four-timestamp offset (Kraken - local): 0.846 ms (min-RTT per 5 min; bound +/- 46.019 ms; RTT min 89.336 ms; server hold 18 us).

![Kraken offset](reports/figures/full-1/clock_kraken_offset.png)

V1, application vs kernel timestamps over 9,644,148 reads: p1 54, p50 105, p90 242, p99 837, p99.9 3299 us. Every later timing result uses kernel timestamps where available.

![app vs kernel](reports/figures/full-1/v1_app_minus_kernel_ccdf.png)

Receive time minus exchange timestamp (raw, includes clock offset) and excess over the rolling floor:

| venue | channel | ts meaning | n | raw p50 (ms) | excess p50 | excess p99 | floor drift range (ms) |
|---|---|---|---|---|---|---|---|
| coinbase | book | last_event_in_batch | 1,909,302 | 14.94 | 7.21 | 58.79 | 6.27 |
| coinbase | heartbeat | publish | 114,763 | 17.96 | 5.13 | 102.50 | 6.52 |
| coinbase | ticker | event | 4,242,817 | 18.13 | 8.98 | 190.55 | 6.64 |
| coinbase | trade | event | 4,242,818 | 18.13 | 8.98 | 190.55 | 6.64 |
| kraken | book | event | 13,668,522 | 58.72 | 12.76 | 183.45 | 3.21 |
| kraken | ticker | event | 3,705,548 | 61.52 | 14.37 | 191.04 | 3.69 |
| kraken | trade | event | 160,708 | 62.96 | 15.59 | 207.34 | 8.21 |
| bitstamp | book_diff | publish | 348,039 | 70.46 | 2.45 | 23.67 | 2.33 |
| bitstamp | book_snapshot_periodic | publish | 1,143,426 | 54.37 | 4.24 | 24.96 | 2.97 |
| bitstamp | trade | event | 211,682 | 70.01 | 10.72 | 91.35 | 4.10 |

## 5. Hidden batch timers (H1)

Method, per connection (venues may batch per subscriber, so connections are never merged): 1 ms count series, Welch-averaged periodogram, max-ratio test (peak over median-smoothed spectrum) calibrated against a simulated null of the max ratio under a flat spectrum; refine the period by maximizing Rayleigh phase concentration; Poisson surrogates with the same rate and N as a false-positive check. Timer scope: on the common period, each connection's epoch-anchored phase is compared; identical phases mean one shared timer, scattered phases mean a timer per connection.

| venue | stream | time domain | conns | msgs | verdict | period (ms, median) | period IQR | Rayleigh R | comb frac | timer scope | phase R across conns | p (sim. null, median) | surrogate FP |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| coinbase | book | recv | 24 | 357,275 | timer (100% of conns) | 10.000 | [10.000, 10.000] | 0.75 | 0.01 | per-connection (independent phase per connection) | 0.35 | 0.001 | 0.00 |
| coinbase | book | exch | 24 | 357,275 | periodic_component (67% of conns) | 100.000 | [10.000, 100.000] | 0.05 | 0.02 |  | 0.24 | 0.001 | n/a |
| coinbase | trade | recv | 24 | 802,602 | event_driven_or_aperiodic (83% of conns) | 567.040 | [9.515, 1,241.222] | 0.08 | 0.05 |  | 0.41 | 0.27 | 0.02 |
| coinbase | trade | exch | 24 | 356,368 | event_driven_or_aperiodic (75% of conns) | 1,665.772 | [665.660, 1,666.557] | 0.10 | 0.00 |  | 0.32 | 0.17 | n/a |
| coinbase | ticker | recv | 24 | 802,602 | event_driven_or_aperiodic (83% of conns) | 567.040 | [9.515, 1,241.222] | 0.08 | 0.05 |  | 0.41 | 0.23 | 0.02 |
| coinbase | ticker | exch | 24 | 356,368 | event_driven_or_aperiodic (75% of conns) | 1,665.772 | [665.660, 1,666.557] | 0.10 | 0.00 |  | 0.32 | 0.17 | n/a |
| coinbase | heartbeat | recv | 24 | 21,501 | timer (100% of conns) | 999.999 | [999.998, 1,000.001] | 1.00 | 0.86 | shared (same phase on every connection) | 1.00 | 0.001 | 0.02 |
| coinbase | heartbeat | exch | 24 | 21,501 | periodic_component (92% of conns) | 71.846 | [71.843, 71.849] | 0.00 | 0.00 |  | 0.07 | 0.001 | n/a |
| kraken | book | recv | 24 | 2,522,175 | event_driven_or_aperiodic (92% of conns) | 109.996 | [109.670, 110.323] | 0.03 | 0.00 |  | 0.38 | 0.2 | 0.00 |
| kraken | book | exch | 24 | 2,310,784 | event_driven_or_aperiodic (88% of conns) | 76.924 | [46.310, 76.924] | 0.02 | 0.00 |  | 0.36 | 0.25 | n/a |
| kraken | trade | recv | 24 | 30,988 | event_driven_or_aperiodic (88% of conns) | 7.585 | [6.294, 8.156] | 0.10 | 0.07 |  | 0.14 | 0.21 | 0.00 |
| kraken | trade | exch | 24 | 30,988 | event_driven_or_aperiodic (92% of conns) | 58.577 | [33.070, 84.083] | 0.10 | 0.11 |  | 0.14 | 0.27 | n/a |
| kraken | ticker | recv | 24 | 714,400 | event_driven_or_aperiodic (79% of conns) | 21.185 | [10.611, 110.651] | 0.04 | 0.10 |  | 0.08 | 0.1 | 0.00 |
| kraken | ticker | exch | 24 | 664,472 | event_driven_or_aperiodic (83% of conns) | 41.376 | [5.779, 489.589] | 0.03 | 0.24 |  | 0.24 | 0.19 | n/a |
| kraken | heartbeat | recv | 24 | 21,352 | timer (100% of conns) | 1,005.229 | [1,003.701, 1,006.618] | 0.74 | 0.38 | per-connection (independent phase per connection) | 0.41 | 0.001 | 0.00 |
| bitstamp | book_snapshot_periodic | recv | 24 | 205,212 | periodic_component (100% of conns) | 200.000 | [200.000, 200.000] | 0.12 | 0.00 |  | 1.00 | 0.001 | 0.00 |
| bitstamp | book_snapshot_periodic | exch | 24 | 205,212 | periodic_component (100% of conns) | 200.000 | [200.000, 200.000] | 0.02 | 0.00 |  | 0.99 | 0.001 | n/a |
| bitstamp | book_diff | recv | 24 | 62,501 | timer (100% of conns) | 325.998 | [325.835, 326.100] | 0.74 | 0.66 | per-connection (independent phase per connection) | 0.08 | 0.001 | 0.00 |
| bitstamp | book_diff | exch | 24 | 62,501 | timer (92% of conns) | 326.020 | [325.835, 326.157] | 0.71 | 0.95 | per-connection (independent phase per connection) | 0.20 | 0.001 | n/a |
| bitstamp | trade | recv | 24 | 37,801 | event_driven_or_aperiodic (88% of conns) | 100.001 | [53.460, 150.703] | 0.15 | 0.04 |  | 0.06 | 0.26 | 0.02 |
| bitstamp | trade | exch | 22 | 22,109 | event_driven_or_aperiodic (86% of conns) | 8.001 | [7.533, 10.805] | 0.09 | 0.16 |  | 0.30 | 0.15 | n/a |

![periodograms](reports/figures/full-1/h1_periodograms.png)
![phase by connection](reports/figures/full-1/h1_phase_by_connection.png)

## 6. Trade vs order-book lag on one connection (H3)

| venue | book stream | trades | T (ms) | mean lag (ms) | 95% CI | median | KS D vs U(0,T) | book first frac | verdict |
|---|---|---|---|---|---|---|---|---|---|
| coinbase | book | 4,242,700 | 10.00 | 25.05 | [24.91, 25.18] | 23.51 | 0.408 | 0.001 | refuted: lag not Uniform(0,T) |
| kraken | book | 160,708 | n/a | 0.65 | [0.60, 0.71] | 0.00 | n/a | 0.000 | book not timer-driven; lag concentrated near 0 |
| bitstamp | book_snapshot_periodic | 211,678 | n/a | 29.85 | [27.75, 31.36] | 33.44 | n/a | 0.161 | book not timer-driven; lag not concentrated |
| bitstamp | book_diff | 211,534 | 326.00 | 161.61 | [159.16, 163.68] | 160.84 | 0.022 | 0.012 | supported: lag ~ Uniform(0,T) |

![trade to book lag](reports/figures/full-1/h3_trade_to_book_lag.png)

## 7. Fan-out race experiment

Design: K identical connections per venue. Every block, all connections are closed and reopened in a fresh random order (seeded, logged). For each message seen once on every connection, the arrival order across connections is ranked using kernel (pcap) timestamps. F1 tests whether subscribe order predicts arrival order (permutation test over blocks); F2 tests whether the order is consistent within a block (Kendall's W).

| venue | ts | blocks | messages | rho(sub order, arrival) | perm p | win share by sub order | Kendall W | blocks w/ order | gap 1st-2nd (us) | spread (us) | app/kernel winner agree |
|---|---|---|---|---|---|---|---|---|---|---|---|
| coinbase | kernel | 32 | 1,068,441 | -0.08 | 0.43 | 23% / 23% / 24% / 30% | 0.37 | 32/32 | 2,011.1 | 8,493.3 | 0.996 |
| kraken | kernel | 32 | 4,328,164 | 0.06 | 0.52 | 26% / 25% / 18% / 30% | 0.26 | 32/32 | 3,522.3 | 14,383.6 | 0.997 |
| bitstamp | kernel | 32 | 415,409 | -0.04 | 0.7 | 28% / 24% / 21% / 27% | 0.73 | 32/32 | 586.5 | 3,539.5 | 0.982 |

coinbase, edge IPs: 104.18.36.178 mean rank 2.68 (n=49); 172.64.151.78 mean rank 2.36 (n=63)

kraken, edge IPs: 104.16.14.28 mean rank 2.55 (n=60); 104.16.15.28 mean rank 2.43 (n=48)

bitstamp, edge IPs: 18.153.224.200 mean rank 2.30 (n=11); 18.158.1.169 mean rank 3.42 (n=10); 18.193.171.110 mean rank 2.46 (n=11); 3.120.155.80 mean rank 2.55 (n=20); 3.123.130.27 mean rank 2.30 (n=18); 35.159.150.24 mean rank 2.61 (n=16); 52.29.254.137 mean rank 2.30 (n=15); 52.59.57.112 mean rank 2.42 (n=14); 63.186.147.33 mean rank 2.36 (n=13)

![win share](reports/figures/full-1/fanout_winshare_by_subscribe_order.png)
![ranks](reports/figures/full-1/fanout_rank_by_block.png)
![spread](reports/figures/full-1/fanout_spread_ccdf.png)

## 8. Feed integrity (H5)

Payload sharing compares message bytes across connections that were alive at the same time. Event-driven streams (trades) should match 100%; a lower share on book streams means the venue builds each subscriber's batches separately (per-connection batching), not that data was lost. Loss is measured by trade-id gaps and checksums.

- **coinbase**: trade ids: 4,242,685 checked, 0 gaps (0 missing), 0 dups, 95% CI on gap rate [0.000000, 0.000001]; payloads identical on every concurrent connection: book 0.2% of 1,724,911, ticker 0.0% of 3,838,728, trade 100.0% of 1,026,102; closes: conn_lost 133
- **kraken**: trade ids: 312,351 checked, 0 gaps (0 missing), 0 dups, 95% CI on gap rate [0.000000, 0.000012]; book CRC32 ok 13668654, bad 0; payloads identical on every concurrent connection: book 100.0% of 3,336,650, ticker 99.5% of 905,583, trade 100.0% of 39,257; closes: conn_lost 132
- **bitstamp**: payloads identical on every concurrent connection: book_diff 100.0% of 83,957, book_snapshot_periodic 100.0% of 275,849, trade 100.0% of 50,795; closes: conn_lost 132, stale 4

## 9. Cross-venue lead-lag (receive time, one clock)

| pair | peak lag median (ms) | IQR over 15-min chunks | pooled peak (ms) |
|---|---|---|---|
| coinbase->kraken | 50.9 | [39.4, 85.4] | 48.0 |
| coinbase->bitstamp | 115.8 | [85.2, 135.4] | 88.0 |
| kraken->bitstamp | 32.7 | [-11.1, 69.4] | 68.0 |

| pair (a vs b) | events | median lead of a (ms) | 95% block-bootstrap CI | a first |
|---|---|---|---|---|
| coinbase_vs_kraken | 1069 | 56.0 | [49.0, 67.0] | 0.67 |
| coinbase_vs_bitstamp | 1023 | 97.0 | [88.0, 108.0] | 0.80 |
| kraken_vs_bitstamp | 1080 | 32.0 | [22.5, 44.0] | 0.60 |

![ccf](reports/figures/full-1/leadlag_ccf.png)
![move races](reports/figures/full-1/leadlag_move_race_winshare.png)

## 10. Limitations

- One vantage point and one capture window; nothing here claims the behavior is stable over time or from elsewhere.
- Several venues terminate TCP/TLS at a CDN edge, so transport-level findings (RTT, fan-out spacing) describe the edge as much as the exchange.
- Kernel timestamps come from the capture point (pcap), not the NIC; GRO state is recorded above.
- Absolute one-way latency needs the venue's clock: only Kraken exposes a sub-ms clock (ping/pong); other comparisons stay in the receive-time domain on one local clock.
- The ground-truth simulator runs on the same host as the client, so its absolute gaps include local send cost; it validates detection and ordering, not microsecond magnitudes.
