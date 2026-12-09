# exchange-latency findings: run `pilot-1`

Window: 2026-12-09 09:38:18 to 09:48:17 UTC (0.17 h). Host: Intel(R) Xeon(R) Platinum 8175M CPU @ 2.50GHz, kernel 7.0.0-1021-aws, iface ens5 (GRO off).

## 1. Summary

- **Timer:** coinbase `heartbeat` is published on a fixed 1000.004 ms timer (Rayleigh R=1.00, n=587).
- **Timer:** bitstamp `book_diff` is published on a fixed 326.184 ms timer (Rayleigh R=0.90, n=1,789).
- **Fan-out (coinbase):** no evidence subscribe order matters (permutation p=0.59); first subscriber wins 22% of messages; weak but consistent order (Kendall W median 0.43); median first-to-last spread 5821 us.
- **Fan-out (kraken):** no evidence subscribe order matters (permutation p=0.71); first subscriber wins 11% of messages; weak but consistent order (Kendall W median 0.31); median first-to-last spread 11137 us.
- **Fan-out (bitstamp):** no evidence subscribe order matters (permutation p=0.14); first subscriber wins 5% of messages; consistent within-block delivery order (Kendall W median 0.73); median first-to-last spread 3124 us.
- **Trade vs book (bitstamp `book_diff`):** book trails the trade by 167.0 ms on average (95% CI [149.2, 183.3]), 1.02x T/2, KS D=0.076: supported: lag ~ Uniform(0,T).
- **Timestamp error:** Python sees each read 120 us (median) / 420 us (p99) after the kernel; 100.00% of reads aligned to TLS records without decryption.
- **Cross-venue races:** coinbase shows large moves first in 69% of 26 events at this vantage point.

## 3. Data and capture quality

| venue | messages | connections | in-block reconnects | TLS |
|---|---|---|---|---|
| bitstamp | 31,174 | 20 | 0 | TLSv1.2 |
| coinbase | 85,619 | 20 | 0 | TLSv1.3 |
| kraken | 166,120 | 20 | 0 | TLSv1.3 |

Writer queue drops (max over run): 0.

pcap alignment per connection (reads matched to TLS records; RTT from SYN/SYN-ACK):

| conn | venue | match rate | RTT (us) | invisible records at start |
|---|---|---|---|---|
| cb-0001 | coinbase | 1.0000 | 1,024.9 | 2 |
| cb-0002 | coinbase | 1.0000 | 1,235.8 | 2 |
| cb-0003 | coinbase | 1.0000 | 778.8 | 2 |
| cb-0004 | coinbase | 1.0000 | 1,166.3 | 2 |
| cb-0005 | coinbase | 1.0000 | 976.6 | 2 |
| cb-0006 | coinbase | 1.0000 | 1,674.7 | 2 |
| cb-0007 | coinbase | 1.0000 | 1,591.1 | 2 |
| cb-0008 | coinbase | 1.0000 | 791.2 | 2 |
| cb-0009 | coinbase | 1.0000 | 1,205.7 | 2 |
| cb-0010 | coinbase | 1.0000 | 786.1 | 2 |
| cb-0011 | coinbase | 1.0000 | 926.7 | 2 |
| cb-0012 | coinbase | 1.0000 | 1,082.7 | 2 |
| cb-0013 | coinbase | 1.0000 | 1,575.9 | 2 |
| cb-0014 | coinbase | 1.0000 | 747.2 | 2 |
| cb-0015 | coinbase | 1.0000 | 1,492.6 | 2 |
| cb-0016 | coinbase | 1.0000 | 1,947.7 | 2 |
| cb-0017 | coinbase | 1.0000 | 953.8 | 2 |
| cb-0018 | coinbase | 1.0000 | 1,603.2 | 2 |
| cb-0019 | coinbase | 1.0000 | 1,507.0 | 2 |
| cb-0020 | coinbase | 1.0000 | 905.2 | 2 |
| kr-0001 | kraken | 1.0000 | 878.7 | 2 |
| kr-0002 | kraken | 1.0000 | 797.8 | 2 |
| kr-0003 | kraken | 1.0000 | 1,208.5 | 2 |
| kr-0004 | kraken | 1.0000 | 1,157.9 | 2 |

tcpdump: `tcpdump: listening on ens5, link-type EN10MB (Ethernet), snapshot length 262144 bytes 389948 packets captured 389948 packets received by filter 0 packets dropped by kernel`

## 4. Clocks and timestamp quality

chrony: stratum 4, |offset| median 1.8 us (max 15.4 us), root dispersion p99 0.367 ms, unsynced samples 0.

Kraken ping/pong four-timestamp offset (Kraken - local): 0.075 ms (min-RTT per 5 min; bound +/- 44.662 ms; RTT min 88.579 ms; server hold 19 us).

![Kraken offset](reports/figures/pilot-1/clock_kraken_offset.png)

V1, application vs kernel timestamps over 140,394 reads: p1 57, p50 120, p90 195, p99 420, p99.9 655 us. Every later timing result uses kernel timestamps where available.

![app vs kernel](reports/figures/pilot-1/v1_app_minus_kernel_ccdf.png)

Receive time minus exchange timestamp (raw, includes clock offset) and excess over the rolling floor:

| venue | channel | ts meaning | n | raw p50 (ms) | excess p50 | excess p99 | floor drift range (ms) |
|---|---|---|---|---|---|---|---|
| coinbase | book | last_event_in_batch | 38,341 | 16.05 | 9.14 | 56.56 | 0.17 |
| coinbase | heartbeat | publish | 2,318 | 16.71 | 5.03 | 72.95 | 1.40 |
| coinbase | ticker | event | 22,460 | 14.63 | 6.44 | 64.85 | 0.60 |
| coinbase | trade | event | 22,460 | 14.63 | 6.44 | 64.85 | 0.60 |
| kraken | book | event | 139,097 | 53.87 | 8.72 | 100.47 | 0.54 |
| kraken | ticker | event | 22,805 | 57.43 | 11.38 | 111.22 | 1.31 |
| kraken | trade | event | 1,564 | 56.51 | 10.76 | 89.44 | 0.15 |
| bitstamp | book_diff | publish | 7,041 | 70.87 | 2.65 | 18.36 | 0.03 |
| bitstamp | book_snapshot_periodic | publish | 23,127 | 54.06 | 4.00 | 20.87 | 0.01 |
| bitstamp | trade | event | 946 | 67.06 | 7.97 | 66.04 | 0.62 |

## 5. Hidden batch timers (H1)

Method: 1 ms count series, Welch-averaged periodogram, max-ratio test with Bonferroni over all frequencies; refine the period by maximizing the Rayleigh phase concentration; Poisson surrogates with the same rate and N as a false-positive check.

| venue | stream | time domain | n | verdict | period (ms) | Rayleigh R | comb frac | phase drift (ms) | p (Bonf.) | surrogate FP |
|---|---|---|---|---|---|---|---|---|---|---|
| coinbase | book | recv | 35,041 | periodic_component | 10.000 | 0.29 | 0.74 | n/a | <1e-4 | 0.00 |
| coinbase | book | exch | 24,015 | periodic_component | 100.001 | 0.05 | 0.01 | n/a | <1e-4 | n/a |
| coinbase | trade | recv | 5,695 | event_driven_or_aperiodic | n/a | n/a | n/a | n/a | 0.071 | 0.04 |
| coinbase | trade | exch | 2,696 | periodic_component | 5.001 | 0.05 | 0.32 | n/a | <1e-4 | n/a |
| coinbase | ticker | recv | 21,432 | event_driven_or_aperiodic | n/a | n/a | n/a | n/a | 0.12 | 0.08 |
| coinbase | ticker | exch | 2,696 | periodic_component | 5.001 | 0.05 | 0.32 | n/a | <1e-4 | n/a |
| coinbase | heartbeat | recv | 587 | timer | 1,000.004 | 1.00 | 0.96 | n/a | <1e-4 | 0.00 |
| coinbase | heartbeat | exch | 587 | timer | 1,000.000 | 1.00 | 1.00 | n/a | <1e-4 | n/a |
| kraken | book | recv | 35,285 | event_driven_or_aperiodic | n/a | n/a | n/a | n/a | 0.36 | 0.02 |
| kraken | book | exch | 32,935 | event_driven_or_aperiodic | n/a | n/a | n/a | n/a | 0.39 | n/a |
| kraken | trade | recv | 395 | insufficient_data | n/a | n/a | n/a | n/a | n/a | n/a |
| kraken | trade | exch | 395 | insufficient_data | n/a | n/a | n/a | n/a | n/a | n/a |
| kraken | ticker | recv | 5,800 | event_driven_or_aperiodic | n/a | n/a | n/a | n/a | 0.42 | 0.00 |
| kraken | ticker | exch | 5,368 | periodic_component | 16.937 | 0.06 | 0.10 | n/a | 0.0017 | n/a |
| kraken | heartbeat | recv | 120 | insufficient_data | n/a | n/a | n/a | n/a | n/a | n/a |
| bitstamp | book_snapshot_periodic | recv | 5,879 | periodic_component | 200.000 | 0.10 | 0.00 | n/a | <1e-4 | 0.00 |
| bitstamp | book_snapshot_periodic | exch | 5,879 | periodic_component | 199.999 | 0.02 | 0.00 | n/a | <1e-4 | n/a |
| bitstamp | book_diff | recv | 1,789 | timer | 326.184 | 0.90 | 0.71 | n/a | <1e-4 | 0.00 |
| bitstamp | book_diff | exch | 1,789 | timer | 326.184 | 0.90 | 0.95 | n/a | <1e-4 | n/a |
| bitstamp | trade | recv | 237 | insufficient_data | n/a | n/a | n/a | n/a | n/a | n/a |
| bitstamp | trade | exch | 148 | insufficient_data | n/a | n/a | n/a | n/a | n/a | n/a |

![periodograms](reports/figures/pilot-1/h1_periodograms.png)
![phase](reports/figures/pilot-1/h1_phase_by_block.png)

## 6. Trade vs order-book lag on one connection (H3)

| venue | book stream | trades | T (ms) | mean lag (ms) | 95% CI | median | KS D vs U(0,T) | book first frac | verdict |
|---|---|---|---|---|---|---|---|---|---|
| coinbase | book | 22,456 | n/a | 25.11 | [24.49, 25.71] | 24.66 | n/a | 0.000 | book not timer-driven; lag not concentrated |
| kraken | book | 1,563 | n/a | 1.89 | [1.25, 2.89] | 0.00 | n/a | 0.000 | book not timer-driven; lag concentrated near 0 |
| bitstamp | book_snapshot_periodic | 946 | n/a | 40.24 | [36.72, 44.61] | 43.78 | n/a | 0.131 | book not timer-driven; lag not concentrated |
| bitstamp | book_diff | 946 | 326.18 | 167.00 | [149.22, 183.35] | 152.25 | 0.076 | 0.004 | supported: lag ~ Uniform(0,T) |

![trade to book lag](reports/figures/pilot-1/h3_trade_to_book_lag.png)

## 7. Fan-out race experiment

Design: K identical connections per venue. Every block, all connections are closed and reopened in a fresh random order (seeded, logged). For each message seen once on every connection, the arrival order across connections is ranked using kernel (pcap) timestamps. F1 tests whether subscribe order predicts arrival order (permutation test over blocks); F2 tests whether the order is consistent within a block (Kendall's W).

| venue | ts | blocks | messages | rho(sub order, arrival) | perm p | win share by sub order | Kendall W | blocks w/ order | gap 1st-2nd (us) | spread (us) | app/kernel winner agree |
|---|---|---|---|---|---|---|---|---|---|---|---|
| coinbase | kernel | 5 | 5,886 | -0.12 | 0.59 | 22% / 26% / 27% / 25% | 0.43 | 5/5 | 1,563.1 | 5,821.3 | 0.997 |
| kraken | kernel | 5 | 37,594 | -0.12 | 0.71 | 11% / 18% / 41% / 30% | 0.31 | 5/5 | 2,694.4 | 11,136.9 | 0.998 |
| bitstamp | kernel | 5 | 7,000 | -0.36 | 0.14 | 5% / 28% / 19% / 48% | 0.73 | 5/5 | 503.7 | 3,124.4 | 0.977 |

coinbase, edge IPs: 104.18.36.178 mean rank 2.45 (n=6); 172.64.151.78 mean rank 2.53 (n=10)

kraken, edge IPs: 104.16.14.28 mean rank 2.74 (n=8); 104.16.15.28 mean rank 2.26 (n=8)

bitstamp, edge IPs: 18.153.224.200 mean rank 3.95 (n=1); 18.158.1.169 mean rank 1.02 (n=1); 18.193.171.110 mean rank 3.33 (n=2); 3.120.155.80 mean rank 1.80 (n=2); 3.123.130.27 mean rank 2.27 (n=5); 35.159.150.24 mean rank 3.39 (n=2); 52.29.254.137 mean rank 2.38 (n=2); 52.59.57.112 mean rank 1.85 (n=3); 63.186.147.33 mean rank 3.16 (n=2)

![win share](reports/figures/pilot-1/fanout_winshare_by_subscribe_order.png)
![ranks](reports/figures/pilot-1/fanout_rank_by_block.png)
![spread](reports/figures/pilot-1/fanout_spread_ccdf.png)

## 8. Feed integrity (H5)

- **coinbase**: trade ids: 22,440 checked, 0 gaps (0 missing), 0 dups, 95% CI on gap rate [0.000000, 0.000164]; messages missing on some concurrent connection: 46716 of 51,632; closes: conn_lost 20
- **kraken**: trade ids: 2,670 checked, 0 gaps (0 missing), 0 dups, 95% CI on gap rate [0.000000, 0.001381]; book CRC32 ok 139117, bad 0; messages missing on some concurrent connection: 12 of 34,790; closes: conn_lost 20
- **bitstamp**: messages missing on some concurrent connection: 4 of 6,329; closes: conn_lost 20

## 10. Limitations

- One vantage point and one capture window; nothing here claims the behavior is stable over time or from elsewhere.
- Several venues terminate TCP/TLS at a CDN edge, so transport-level findings (RTT, fan-out spacing) describe the edge as much as the exchange.
- Kernel timestamps come from the capture point (pcap), not the NIC; GRO state is recorded above.
- Absolute one-way latency needs the venue's clock: only Kraken exposes a sub-ms clock (ping/pong); other comparisons stay in the receive-time domain on one local clock.
- The ground-truth simulator runs on the same host as the client, so its absolute gaps include local send cost; it validates detection and ordering, not microsecond magnitudes.
