"""Static figures (matplotlib, PNG 150 dpi). Fixed categorical order: venue/series identity never cycles."""
from __future__ import annotations

import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
VENUE_COLOR = {"coinbase": SERIES[0], "kraken": SERIES[1], "bitstamp": SERIES[2], "sim": SERIES[6]}
TEXT2 = "#666666"
GRID = "#e6e6e6"

plt.rcParams.update({
    "figure.dpi": 150, "savefig.dpi": 150, "font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9,
    "axes.edgecolor": "#bbbbbb", "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
    "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False, "lines.linewidth": 2,
})


def _save(R, fig, name, note=""):
    fig.text(0.995, 0.005, f"run {R.run_id}" + (f" | {note}" if note else ""), ha="right", va="bottom",
             fontsize=6.5, color=TEXT2)
    fig.tight_layout()
    fig.savefig(os.path.join(R.figs, name), bbox_inches="tight")
    plt.close(fig)


# ------------------------------------------------------------------ H1
def h1_figures(R, out, specs):
    rec = [s for s in out["streams"] if s["domain"] == "recv" and (s["venue"], s["channel"], "recv") in specs]
    if not rec:
        return
    n = len(rec)
    fig, axes = plt.subplots(n, 1, figsize=(7, 1.5 * n + 0.6), sharex=True)
    axes = np.atleast_1d(axes)
    for ax, s in zip(axes, rec):
        sp = specs[(s["venue"], s["channel"], "recv")]
        ax.semilogy(sp["f"], sp["ratio"], color=VENUE_COLOR.get(s["venue"], SERIES[0]), linewidth=0.8)
        lab = f"{s['venue']} {s['channel']}: {s['verdict']}"
        if s.get("period_ms"):
            lab += f", T={s['period_ms']:.3f} ms"
        ax.set_title(lab, loc="left", fontsize=8)
        ax.set_ylabel("power / local median")
    axes[-1].set_xlabel("frequency (Hz)")
    _save(R, fig, "h1_periodograms.png", "receive-time domain, Welch-averaged, 1 ms bins")
    # per-connection timer phase: one row per timer stream, one dot per connection
    tim = [x for x in out["streams"] if x.get("verdict") == "timer" and x.get("phase_across_conns_ms")
           and x["domain"] == "recv"]
    if tim:
        fig, ax = plt.subplots(figsize=(7, 0.6 * len(tim) + 1.2))
        for i, x in enumerate(tim):
            ph = np.array(x["phase_across_conns_ms"]) / x["period_ms"]
            ax.scatter(ph, np.full(len(ph), i), s=14, color=VENUE_COLOR.get(x["venue"], SERIES[0]), alpha=0.8)
        ax.set_yticks(range(len(tim)))
        ax.set_yticklabels([f"{x['venue']} {x['channel']} (T={x['period_ms']:.1f} ms, R={x['phase_across_conns_R']:.2f})"
                            for x in tim], fontsize=7)
        ax.set_xlim(0, 1)
        ax.set_xlabel("timer phase of each connection (fraction of period, epoch-anchored)")
        ax.set_title("Shared timer (dots stack) vs per-connection timer (dots spread)", loc="left")
        _save(R, fig, "h1_phase_by_connection.png", "receive-time domain; one dot per connection")


# ------------------------------------------------------------------ H3
def h3_figures(R, out, lagsets):
    if not lagsets:
        return
    n = len(lagsets)
    fig, axes = plt.subplots(1, n, figsize=(3.2 * n, 2.8))
    axes = np.atleast_1d(axes)
    for ax, ((v, ch), (lag, T)) in zip(axes, lagsets.items()):
        hi = (2 * T) if T else np.quantile(lag, 0.99)
        x = lag[(lag >= -5) & (lag <= hi)]
        ax.hist(x, bins=80, color=VENUE_COLOR[v], edgecolor="white", linewidth=0.3)
        if T:
            ax.axvline(T, color=TEXT2, linestyle="--", linewidth=1)
            ax.text(T, ax.get_ylim()[1] * 0.95, f" T={T:.1f} ms", fontsize=7, color=TEXT2, va="top")
        ax.set_title(f"{v} trade -> {ch}", fontsize=8, loc="left")
        ax.set_xlabel("book arrival - trade arrival (ms)")
    axes[0].set_ylabel("trades")
    _save(R, fig, "h3_trade_to_book_lag.png", "same TCP connection; dashed = book timer period from H1")


# ------------------------------------------------------------------ fan-out
def fanout_figures(R, out, pms):
    vs = list(out["venues"])
    if not vs:
        return
    fig, axes = plt.subplots(1, len(vs), figsize=(3.2 * len(vs), 2.8), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, v in zip(axes, vs):
        r = out["venues"][v]
        ws = r["F1_win_share_by_subrank_mean"]
        ax.bar(range(1, len(ws) + 1), ws, color=VENUE_COLOR.get(v, SERIES[0]), width=0.6)
        ax.axhline(1 / len(ws), color=TEXT2, linestyle="--", linewidth=1)
        ax.set_xticks(range(1, len(ws) + 1))
        ax.set_xlabel("subscribe order in block (1 = first)")
        ax.set_title(f"{v}: perm p={r['F1_perm_p']:.3g}", fontsize=8, loc="left")
    axes[0].set_ylabel("share of messages received first")
    _save(R, fig, "fanout_winshare_by_subscribe_order.png", f"dashed = no-effect level; ts={out['venues'][vs[0]]['ts_source']}")
    # spread CCDF
    fig, ax = plt.subplots(figsize=(5.5, 3.2))
    for v, pm in pms.items():
        x = np.sort(pm.spread_us.to_numpy())
        y = 1 - np.arange(len(x)) / len(x)
        ax.loglog(np.maximum(x, 0.1), y, color=VENUE_COLOR.get(v, SERIES[0]), label=v)
    ax.set_xlabel("last - first arrival across connections (us)")
    ax.set_ylabel("P(spread > x)")
    ax.set_title("How far apart identical messages land on parallel connections", loc="left")
    ax.legend()
    _save(R, fig, "fanout_spread_ccdf.png")
    # per-block mean rank heatmap-like dot plot
    fig, axes = plt.subplots(1, len(vs), figsize=(3.2 * len(vs), 2.8), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, v in zip(axes, vs):
        for bk in out["venues"][v]["blocks"]:
            for sr, mr in zip(bk["sub_rank"], bk["mean_rank"]):
                ax.scatter(sr + 1 + (bk["block"] % 5 - 2) * 0.04, mr, s=10, color=VENUE_COLOR.get(v, SERIES[0]), alpha=0.7)
        ax.set_xlabel("subscribe order (1 = first)")
        ax.set_title(f"{v}: W median {out['venues'][v]['F2_kendall_W_median']:.2f}", fontsize=8, loc="left")
    axes[0].set_ylabel("mean arrival rank in block")
    _save(R, fig, "fanout_rank_by_block.png", "one dot per connection per block")


# ------------------------------------------------------------------ V1
def v1_figures(R, km):
    if not len(km):
        return
    fig, ax = plt.subplots(figsize=(5.5, 3.2))
    for v, g in km.groupby("venue"):
        x = np.sort(g.app_minus_kernel_ns.astype(np.int64).to_numpy() / 1e3)
        y = 1 - np.arange(len(x)) / len(x)
        ax.loglog(np.maximum(x, 0.1), y, color=VENUE_COLOR.get(v, SERIES[0]), label=v)
    ax.set_xlabel("app timestamp - kernel (pcap) timestamp (us)")
    ax.set_ylabel("P(delay > x)")
    ax.set_title("How late Python sees each socket read", loc="left")
    ax.legend()
    _save(R, fig, "v1_app_minus_kernel_ccdf.png")


# ------------------------------------------------------------------ clock
def clock_figures(R, res):
    ko = res.get("kraken_ntp")
    if ko and ko.get("series"):
        s = ko["series"]
        t = (np.array(s["t"]) - s["t"][0]) / 3.6e12
        fig, ax = plt.subplots(figsize=(5.5, 2.8))
        ax.errorbar(t, np.array(s["off"]) / 1e6, yerr=np.array(s["rtt"]) / 2e6, fmt="o", markersize=4,
                    color=VENUE_COLOR["kraken"], elinewidth=1)
        ax.set_xlabel("hours into run")
        ax.set_ylabel("Kraken clock - local clock (ms)")
        ax.set_title("Kraken ping/pong offset (min-RTT per 5 min; bars = RTT/2 bound)", loc="left")
        _save(R, fig, "clock_kraken_offset.png")


# ------------------------------------------------------------------ lead-lag
def leadlag_figures(R, out, curves):
    if not curves:
        return
    fig, ax = plt.subplots(figsize=(6, 3.2))
    for i, ((a, b), (lags, c)) in enumerate(curves.items()):
        ax.plot(lags, c, color=SERIES[i % 8], linewidth=1.2, label=f"{a} -> {b}")
    ax.axvline(0, color=TEXT2, linewidth=0.8)
    ax.set_xlim(-200, 200)
    ax.set_xlabel("lag (ms); peak > 0 means first venue leads")
    ax.set_ylabel("corr of 10 ms mid returns")
    ax.set_title("Cross-venue lead-lag at our vantage point (receive time)", loc="left")
    ax.legend(fontsize=7)
    _save(R, fig, "leadlag_ccf.png")
    races = out.get("move_races", {})
    if races.get("win_share"):
        fig, ax = plt.subplots(figsize=(4.5, 2.8))
        vs = list(races["win_share"])
        sh = [races["win_share"][v]["share"] for v in vs]
        lo = [sh[i] - races["win_share"][v]["ci95"][0] for i, v in enumerate(vs)]
        hi = [races["win_share"][v]["ci95"][1] - sh[i] for i, v in enumerate(vs)]
        ax.bar(vs, sh, color=[VENUE_COLOR[v] for v in vs], width=0.55, yerr=[lo, hi], ecolor=TEXT2, capsize=3)
        ax.set_ylabel("share of move races won")
        ax.set_title(f"First feed to show a large move (n={races['n_events']})", loc="left")
        _save(R, fig, "leadlag_move_race_winshare.png", "Wilson 95% CI")
