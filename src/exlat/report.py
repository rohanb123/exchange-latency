"""Build REPORT.md for a run from results/*.json and figures. No hand-typed numbers."""
from __future__ import annotations

import glob
import json
import os

import pandas as pd

from .analysis.data import Run


def _f(x, nd=2, unit=""):
    if x is None:
        return "n/a"
    try:
        if isinstance(x, (list, tuple)):
            return "[" + ", ".join(_f(v, nd) for v in x) + "]" + unit
        return f"{x:,.{nd}f}{unit}"
    except (TypeError, ValueError):
        return str(x)


def _p(x):
    if x is None:
        return "n/a"
    return f"{x:.2g}" if x >= 1e-4 else "<1e-4"


def _table(rows, cols):
    if not rows:
        return "_none_\n"
    out = "| " + " | ".join(cols) + " |\n|" + "---|" * len(cols) + "\n"
    for r in rows:
        out += "| " + " | ".join(str(c) for c in r) + " |\n"
    return out


def _fig(R, name, alt):
    p = os.path.join(R.figs, name)
    if os.path.exists(p):
        return f"![{alt}]({os.path.relpath(p, '.')})\n"
    return ""


def build_report(run_id: str, data_dir: str = "data", out_path: str | None = None):
    R = Run(run_id, data_dir)
    res = {n: R.load_result(n) for n in ("h1", "h3", "fanout", "v1", "clock", "h5", "leadlag", "_status", "_pcap_summary")}
    meta = {}
    mp = os.path.join(data_dir, "raw", run_id, "meta.json")
    if os.path.exists(mp):
        try:
            meta = json.load(open(mp))
        except json.JSONDecodeError:
            meta = {}
    truth = None
    tp = os.path.join(data_dir, "sim", run_id, "truth.json")
    if os.path.exists(tp):
        truth = json.load(open(tp))
    msgs = R.table("msgs", columns=["venue", "conn_id", "recv_real_ns", "channel"])
    conns = R.conns
    L = []
    L.append(f"# exchange-latency findings: run `{run_id}`\n")
    if len(msgs):
        t0, t1 = msgs.recv_real_ns.min(), msgs.recv_real_ns.max()
        L.append(f"Window: {pd.Timestamp(t0, unit='ns', tz='UTC'):%Y-%m-%d %H:%M:%S} to "
                 f"{pd.Timestamp(t1, unit='ns', tz='UTC'):%H:%M:%S} UTC ({(t1 - t0) / 3.6e12:.2f} h). "
                 f"Host: {meta.get('cpu', 'n/a')}, kernel {meta.get('kernel', 'n/a')}, iface {meta.get('iface', 'n/a')} "
                 f"(GRO {meta.get('gro', 'n/a')}).\n")
    # ---------------- summary
    L.append("## 1. Summary\n")
    bullets = []
    h1 = res["h1"] or {"streams": []}
    for s in h1["streams"]:
        if s["domain"] == "recv" and s.get("verdict") == "timer":
            scope = s.get("timer_scope", "")
            bullets.append(f"**Timer:** {s['venue']} `{s['channel']}` is published on a fixed {s['period_ms']:.3f} ms timer "
                           f"(Rayleigh R={s['rayleigh_R']:.2f}, {s.get('n_conns', 1)} connections" +
                           (f"; {scope}" if scope else "") + ").")
    fo = (res["fanout"] or {}).get("venues", {})
    for v, r in fo.items():
        ws = r["F1_win_share_by_subrank_mean"]
        bullets.append(f"**Fan-out ({v}):** {r['verdicts']['F1']} (permutation p={_p(r['F1_perm_p'])}); "
                       f"first subscriber wins {ws[0]:.0%} of messages; {r['verdicts']['F2']} "
                       f"(Kendall W median {r['F2_kendall_W_median']:.2f}); median first-to-last spread "
                       f"{r['F4_spread_us_median']:.0f} us.")
    for pr in (res["h3"] or {}).get("pairs", []):
        if pr.get("book_period_ms"):
            bullets.append(f"**Trade vs book ({pr['venue']} `{pr['book_channel']}`):** book trails the trade by "
                           f"{pr['mean_lag_ms']:.1f} ms on average (95% CI {_f(pr['mean_lag_ci95'], 1)}), "
                           f"{pr['mean_over_half_T']:.2f}x T/2, KS D={pr['ks_D_vs_uniform_0_T']:.3f}: {pr['verdict']}.")
    v1 = res["v1"] or {}
    if v1.get("available"):
        q = v1["app_minus_kernel_us"]
        bullets.append(f"**Timestamp error:** Python sees each read {q['0.5']:.0f} us (median) / {q['0.99']:.0f} us (p99) "
                       f"after the kernel; {v1['match_rate_overall']:.2%} of reads aligned to TLS records without decryption.")
    ll = (res["leadlag"] or {}).get("move_races", {})
    if ll.get("win_share"):
        best = max(ll["win_share"], key=lambda v: ll["win_share"][v]["share"])
        bullets.append(f"**Cross-venue races:** {best} shows large moves first in "
                       f"{ll['win_share'][best]['share']:.0%} of {ll['n_events']} events at this vantage point.")
    L += [f"- {b}" for b in bullets] + [""]
    # ---------------- ground truth
    if truth:
        L.append("## 2. Ground-truth check (simulated exchange)\n")
        L.append("The simulator's parameters are sealed in `truth.json` and are never read by the analysis code; "
                 "this table is the only place they meet.\n")
        rows = []
        bk = next((s for s in h1["streams"] if s["venue"] == "sim" and s["channel"] == "book" and s["domain"] == "recv"), None)
        if bk:
            rows.append(("book batch period", f"{truth['book_period_ms']} ms",
                         f"{bk.get('period_ms', float('nan')):.4f} ms ({bk['verdict']})"))
        if bk and truth.get("book_timer_scope"):
            rows.append(("book timer scope", truth["book_timer_scope"],
                         f"{bk.get('timer_scope', 'n/a')} (phase R across conns {bk.get('phase_across_conns_R', float('nan')):.2f})"))
        tr = next((s for s in h1["streams"] if s["venue"] == "sim" and s["channel"] == "trade" and s["domain"] == "recv"), None)
        if tr:
            rows.append(("trades", "event-driven (Poisson)", tr["verdict"]))
        if "sim" in fo:
            r = fo["sim"]
            rows.append(("fan-out order", truth["fanout_order"], f"{r['verdicts']['F1']}; first subscriber wins "
                                                                  f"{r['F1_win_share_by_subrank_mean'][0]:.1%}"))
            rows.append(("gap between subscribers", f">= {truth['fanout_gap_us']} us (busy-wait) + send cost",
                         f"median {r['F4_gap12_us_median']:.1f} us"))
        h3s = next((p for p in (res["h3"] or {}).get("pairs", []) if p["venue"] == "sim"), None)
        if h3s:
            rows.append(("trade->book lag", f"Uniform(0, {truth['book_period_ms']} ms)",
                         f"mean {h3s['mean_lag_ms']:.2f} ms, KS D {h3s.get('ks_D_vs_uniform_0_T', float('nan')):.3f}"))
        L.append(_table(rows, ["mechanism", "truth (hidden)", "inferred blind"]))
    # ---------------- data
    L.append("## 3. Data and capture quality\n")
    if len(msgs):
        rows = []
        cl = R.table("closes")
        for v, g in msgs.groupby("venue"):
            cv = conns[conns.venue == v]
            rows.append((v, f"{len(g):,}", g.conn_id.nunique(), int((cv["rank"] < 0).sum()) if len(cv) else 0,
                         ", ".join(sorted(cv.tls.dropna().unique())) if len(cv) else ""))
        L.append(_table(rows, ["venue", "messages", "connections", "in-block reconnects", "TLS"]))
    drops = R.table("drops")
    if len(drops):
        L.append(f"Writer queue drops (max over run): {int(drops.n.max())}.\n")
    ps = res["_pcap_summary"] or {}
    pr = [(k, v.get("venue"), _f(v.get("match_rate"), 4), _f((v.get("rtt_syn_ns") or 0) / 1e3, 1), v.get("start_skip"))
          for k, v in ps.items() if isinstance(v, dict) and v.get("found")]
    if pr:
        L.append("pcap alignment per connection (reads matched to TLS records; RTT from SYN/SYN-ACK):\n")
        L.append(_table(pr[:24], ["conn", "venue", "match rate", "RTT (us)", "invisible records at start"]))
    if ps.get("_tcpdump_log"):
        L.append("tcpdump: `" + " ".join(ps["_tcpdump_log"].split()) + "`\n")
    # ---------------- clocks
    L.append("## 4. Clocks and timestamp quality\n")
    ck = res["clock"] or {}
    if ck.get("chrony"):
        c = ck["chrony"]
        L.append(f"chrony: stratum {c['stratum']}, |offset| median {c['abs_sys_offset_us_p50']:.1f} us "
                 f"(max {c['abs_sys_offset_us_max']:.1f} us), root dispersion p99 {c['root_dispersion_ms_p99']:.3f} ms, "
                 f"unsynced samples {c['unsynced_samples']}.\n")
    if ck.get("kraken_ntp"):
        k = ck["kraken_ntp"]
        L.append(f"Kraken ping/pong four-timestamp offset (Kraken - local): {k['offset_ms_minrtt_median']:.3f} ms "
                 f"(min-RTT per 5 min; bound +/- {k['error_bound_ms']:.3f} ms; RTT min {k['rtt_ms_min']:.3f} ms; "
                 f"server hold {k['server_hold_us_median']:.0f} us).\n")
        L.append(_fig(R, "clock_kraken_offset.png", "Kraken offset"))
    if v1.get("available"):
        q = v1["app_minus_kernel_us"]
        L.append(f"V1, application vs kernel timestamps over {v1['n_reads']:,} reads: p1 {q['0.01']:.0f}, "
                 f"p50 {q['0.5']:.0f}, p90 {q['0.9']:.0f}, p99 {q['0.99']:.0f}, p99.9 {q['0.999']:.0f} us. "
                 f"Every later timing result uses kernel timestamps where available.\n")
        L.append(_fig(R, "v1_app_minus_kernel_ccdf.png", "app vs kernel"))
    lat = ck.get("latency") or []
    if lat:
        rows = [(x["venue"], x["channel"], x["exch_sem"], f"{x['n']:,}", _f(x["L_raw_ms"]["0.5"]),
                 _f(x["excess_ms"]["0.5"]), _f(x["excess_ms"]["0.99"]), _f(x["floor_ms_range"]))
                for x in lat]
        L.append("Receive time minus exchange timestamp (raw, includes clock offset) and excess over the rolling floor:\n")
        L.append(_table(rows, ["venue", "channel", "ts meaning", "n", "raw p50 (ms)", "excess p50", "excess p99",
                               "floor drift range (ms)"]))
    # ---------------- H1
    L.append("## 5. Hidden batch timers (H1)\n")
    L.append("Method, per connection (venues may batch per subscriber, so connections are never merged): 1 ms count "
             "series, Welch-averaged periodogram, max-ratio test (peak over median-smoothed spectrum) calibrated against a simulated null of the max ratio under a flat spectrum; refine the period "
             "by maximizing Rayleigh phase concentration; Poisson surrogates with the same rate and N as a "
             "false-positive check. Timer scope: on the common period, each connection's epoch-anchored phase is "
             "compared; identical phases mean one shared timer, scattered phases mean a timer per connection.\n")
    rows = [(s["venue"], s["channel"], s["domain"], s.get("n_conns", 0), f"{s.get('n', 0):,}",
             f"{s['verdict']}" + (f" ({s['verdict_share']:.0%} of conns)" if s.get("verdict_share") is not None else ""),
             _f(s.get("period_ms"), 3), _f(s.get("period_ms_iqr"), 3), _f(s.get("rayleigh_R"), 2),
             _f(s.get("comb_fraction"), 2), s.get("timer_scope", "n/a") if s.get("verdict") == "timer" else "",
             _f(s.get("phase_across_conns_R"), 2), _p(s.get("p_bonf")), _f(s.get("surrogate_fp_rate"), 2))
            for s in h1["streams"]]
    L.append(_table(rows, ["venue", "stream", "time domain", "conns", "msgs", "verdict", "period (ms, median)",
                           "period IQR", "Rayleigh R", "comb frac", "timer scope", "phase R across conns",
                           "p (sim. null, median)", "surrogate FP"]))
    L.append(_fig(R, "h1_periodograms.png", "periodograms") + _fig(R, "h1_phase_by_connection.png", "phase by connection"))
    # ---------------- H3
    L.append("## 6. Trade vs order-book lag on one connection (H3)\n")
    rows = [(p["venue"], p["book_channel"], f"{p['n']:,}", _f(p.get("book_period_ms"), 2), _f(p["mean_lag_ms"]),
             _f(p["mean_lag_ci95"]), _f(p["lag_ms_quantiles"]["0.5"]), _f(p.get("ks_D_vs_uniform_0_T"), 3),
             _f(p["frac_negative"], 3), p["verdict"]) for p in (res["h3"] or {}).get("pairs", [])]
    L.append(_table(rows, ["venue", "book stream", "trades", "T (ms)", "mean lag (ms)", "95% CI", "median",
                           "KS D vs U(0,T)", "book first frac", "verdict"]))
    L.append(_fig(R, "h3_trade_to_book_lag.png", "trade to book lag"))
    # ---------------- fan-out
    L.append("## 7. Fan-out race experiment\n")
    L.append("Design: K identical connections per venue. Every block, all connections are closed and reopened in a "
             "fresh random order (seeded, logged). For each message seen once on every connection, the arrival order "
             "across connections is ranked using kernel (pcap) timestamps. F1 tests whether subscribe order predicts "
             "arrival order (permutation test over blocks); F2 tests whether the order is consistent within a block "
             "(Kendall's W).\n")
    rows = []
    for v, r in fo.items():
        rows.append((v, r["ts_source"], r["n_blocks"], f"{r['n_msgs']:,}", _f(r["F1_mean_spearman"]), _p(r["F1_perm_p"]),
                     " / ".join(f"{x:.0%}" for x in r["F1_win_share_by_subrank_mean"]), _f(r["F2_kendall_W_median"]),
                     f"{r['F2_blocks_significant']}/{r['n_blocks']}", _f(r["F4_gap12_us_median"], 1),
                     _f(r["F4_spread_us_median"], 1), _f(r.get("F5_app_kernel_winner_agreement"), 3)))
    L.append(_table(rows, ["venue", "ts", "blocks", "messages", "rho(sub order, arrival)", "perm p",
                           "win share by sub order", "Kendall W", "blocks w/ order", "gap 1st-2nd (us)",
                           "spread (us)", "app/kernel winner agree"]))
    for v, r in fo.items():
        if r.get("F3_ip"):
            L.append(f"{v}, edge IPs: " + "; ".join(f"{x['rip']} mean rank {x['mean']:.2f} (n={x['count']})"
                                                    for x in r["F3_ip"]["mean_rank_by_ip"]) + "\n")
    L.append(_fig(R, "fanout_winshare_by_subscribe_order.png", "win share") + _fig(R, "fanout_rank_by_block.png", "ranks")
             + _fig(R, "fanout_spread_ccdf.png", "spread"))
    # ---------------- H5
    h5 = res["h5"] or {}
    if h5.get("venues"):
        L.append("## 8. Feed integrity (H5)\n")
        L.append("Payload sharing compares message bytes across connections that were alive at the same time. "
                 "Event-driven streams (trades) should match 100%; a lower share on book streams means the venue "
                 "builds each subscriber's batches separately (per-connection batching), not that data was lost. "
                 "Loss is measured by trade-id gaps and checksums.\n")
        for v, x in h5["venues"].items():
            parts = []
            if "trade_id_continuity" in x:
                t = x["trade_id_continuity"]
                parts.append(f"trade ids: {t['n']:,} checked, {t['gaps']} gaps ({t['missing']} missing), "
                             f"{t['dups']} dups, 95% CI on gap rate {_f(t['gap_rate_ci95'], 6)}")
            if "book_checksum" in x:
                parts.append(f"book CRC32 ok {x['book_checksum']['ok']}, bad {x['book_checksum']['bad']}")
            cc = x.get("cross_connection_payloads")
            if cc:
                parts.append("payloads identical on every concurrent connection: " + ", ".join(
                    f"{ch} {d['share_identical']:.1%} of {d['n_keys']:,}" for ch, d in cc.items()
                    if d.get("share_identical") is not None))
            if x.get("closes_by_reason"):
                parts.append("closes: " + ", ".join(f"{k} {n}" for k, n in x["closes_by_reason"].items()))
            L.append(f"- **{v}**: " + "; ".join(parts))
        L.append("")
    # ---------------- lead lag
    lr = res["leadlag"] or {}
    if lr.get("ccf"):
        L.append("## 9. Cross-venue lead-lag (receive time, one clock)\n")
        rows = [(k, _f(v["peak_lag_ms_median_over_chunks"], 1), _f(v["peak_lag_ms_iqr"], 1), _f(v["pooled_peak_lag_ms"], 1))
                for k, v in lr["ccf"].items()]
        L.append(_table(rows, ["pair", "peak lag median (ms)", "IQR over 15-min chunks", "pooled peak (ms)"]))
        if ll.get("pairwise"):
            rows = [(k, v["n"], _f(v["median_lead_ms"], 1), _f(v["ci95"], 1), _f(v["a_first_frac"], 2))
                    for k, v in ll["pairwise"].items()]
            L.append(_table(rows, ["pair (a vs b)", "events", "median lead of a (ms)", "95% block-bootstrap CI",
                                   "a first"]))
        L.append(_fig(R, "leadlag_ccf.png", "ccf") + _fig(R, "leadlag_move_race_winshare.png", "move races"))
    # ---------------- limits
    L.append("## 10. Limitations\n")
    L += ["- One vantage point and one capture window; nothing here claims the behavior is stable over time or "
          "from elsewhere.",
          "- Several venues terminate TCP/TLS at a CDN edge, so transport-level findings (RTT, fan-out spacing) describe "
          "the edge as much as the exchange.",
          "- Kernel timestamps come from the capture point (pcap), not the NIC; GRO state is recorded above.",
          "- Absolute one-way latency needs the venue's clock: only Kraken exposes a sub-ms clock (ping/pong); other "
          "comparisons stay in the receive-time domain on one local clock.",
          "- The ground-truth simulator runs on the same host as the client, so its absolute gaps include local send "
          "cost; it validates detection and ordering, not microsecond magnitudes.", ""]
    st = res["_status"] or {}
    bad = {k: v for k, v in st.items() if not str(v).startswith("ok")}
    if bad:
        L.append("Analysis steps that failed: " + json.dumps(bad) + "\n")
    text = "\n".join(L)
    out_path = out_path or os.path.join("reports", f"REPORT-{run_id}.md")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as f:
        f.write(text)
    print(f"report: {out_path}")
    return out_path
