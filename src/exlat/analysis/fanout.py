"""Fan-out race experiment: K identical connections, randomized subscribe order per block.

Questions (pre-registered):
  F1  Does subscribe order decide who receives a message first? (permutation test across blocks)
  F2  Within a block, is the delivery order across connections consistent? (Kendall's W / Friedman)
  F3  Does the edge IP explain the order?
  F4  How large are the gaps between first and last connection?
  F5  Do application timestamps tell the same story as kernel (pcap) timestamps?
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats as ss

WARMUP_NS = 10_000_000_000


def block_matrix(m: pd.DataFrame, conn_ids: list[str], tcol: str):
    """keys x conns matrix of arrival times for keys seen exactly once on every conn."""
    mm = m[m.conn_id.isin(conn_ids)]
    dup = mm.duplicated(["conn_id", "key"], keep=False)
    mm = mm[~dup]
    piv = mm.pivot_table(index="key", columns="conn_id", values=tcol, aggfunc="first")
    piv = piv.dropna()
    piv = piv[[c for c in conn_ids if c in piv.columns]]
    ch = mm.drop_duplicates("key").set_index("key")["channel"].reindex(piv.index)
    return piv.astype(np.int64), ch


def kendalls_w(ranks: np.ndarray):
    """ranks: n_items x k (rank of each conn per message). W in [0,1]."""
    n, k = ranks.shape
    if n < 2 or k < 2:
        return math.nan, math.nan
    Rj = ranks.sum(axis=0)
    S = ((Rj - Rj.mean()) ** 2).sum()
    W = 12 * S / (n ** 2 * (k ** 3 - k))
    chi2 = n * (k - 1) * W
    p = float(ss.chi2.sf(chi2, k - 1))
    return float(W), p


def analyze_venue(R, venue: str, P: dict):
    conns = R.conns
    c = conns[(conns.venue == venue) & (conns["rank"] >= 0)].copy()
    if not len(c):
        return None
    m = R.msgs(venue, columns=["venue", "conn_id", "read_id", "recv_real_ns", "channel", "key"])
    if not len(m):
        return None
    use_kernel = P["fanout"]["use_kernel_ts"] and R.has_kernel
    tcol = "t_best" if use_kernel else "recv_real_ns"
    blocks = []
    per_msg = []
    rng = np.random.default_rng(P["seed"])
    for b, cb in c.groupby("block"):
        cb = cb.sort_values("rank")
        if len(cb) < P["fanout"]["min_conns"]:
            continue
        ids = cb.conn_id.tolist()
        # only connections that survived the whole block (no in-block reconnect replaced them)
        piv, ch = block_matrix(m, ids, tcol)
        if len(piv) < 50:
            continue
        t_ready = int(cb.t_open_real.max()) + WARMUP_NS
        keep = piv.min(axis=1) >= t_ready
        piv, ch = piv[keep], ch[keep]
        if len(piv) < 50:
            continue
        T = piv.to_numpy()
        ranks = ss.rankdata(T, axis=1, method="average")  # 1 = first
        first = T.min(axis=1)
        sub_rank = cb.set_index("conn_id").loc[piv.columns, "rank"].to_numpy()
        mean_rank = ranks.mean(axis=0)
        winners = (T == first[:, None])
        win_share = (winners / winners.sum(axis=1, keepdims=True)).mean(axis=0)
        rho = ss.spearmanr(sub_rank, mean_rank).statistic if len(set(mean_rank)) > 1 else 0.0
        W, pW = kendalls_w(ranks)
        Ts = np.sort(T, axis=1)
        gap12 = (Ts[:, 1] - Ts[:, 0]) / 1e3
        spread = (Ts[:, -1] - Ts[:, 0]) / 1e3
        # F5: app-domain view of the same messages
        agree = math.nan
        if use_kernel:
            piv_app, _ = block_matrix(m, ids, "recv_real_ns")
            piv_app = piv_app.reindex(index=piv.index, columns=piv.columns)
            ok = piv_app.notna().all(axis=1).to_numpy()
            if ok.any():
                A = piv_app[ok].to_numpy(np.int64)
                agree = float(np.mean(np.argmin(A, axis=1) == np.argmin(T[ok], axis=1)))
        ips = cb.set_index("conn_id").loc[piv.columns, "rip"].tolist()
        blocks.append({
            "block": int(b), "n_msgs": int(len(piv)), "conns": list(piv.columns), "sub_rank": sub_rank.tolist(),
            "rip": ips, "win_share": win_share.tolist(), "mean_rank": mean_rank.tolist(), "spearman_subrank_meanrank": float(rho),
            "kendall_W": W, "friedman_p": pW,
            "gap12_us_median": float(np.median(gap12)), "spread_us_median": float(np.median(spread)),
            "spread_us_p90": float(np.quantile(spread, 0.9)), "app_kernel_winner_agreement": agree,
            "win_share_by_subrank": [float(win_share[list(sub_rank).index(r)]) if r in sub_rank else None
                                     for r in range(len(cb))],
        })
        per_msg.append(pd.DataFrame({"block": int(b), "channel": ch.to_numpy(), "gap12_us": gap12, "spread_us": spread,
                                     "t": first}))
    if not blocks:
        return None
    # F1: permutation test, H0: subscribe rank is exchangeable with arrival order within each block
    obs = np.mean([bk["spearman_subrank_meanrank"] for bk in blocks])
    nperm = 10000
    null = np.zeros(nperm)
    for bk in blocks:
        x = np.array(bk["mean_rank"], dtype=float)
        k = len(x)
        rx = ss.rankdata(x)
        rx = rx - rx.mean()
        if not np.any(rx):
            continue
        perms = np.argsort(rng.random((nperm, k)), axis=1).astype(float)
        perms -= perms.mean(axis=1, keepdims=True)
        null += (perms @ rx) / (np.linalg.norm(perms, axis=1) * np.linalg.norm(rx))
    null /= len(blocks)
    p_perm = float((np.sum(np.abs(null) >= abs(obs)) + 1) / (nperm + 1))
    # pooled win share by subscribe rank (first subscriber, second, ...)
    k = max(len(bk["sub_rank"]) for bk in blocks)
    by_rank = np.array([[bk["win_share_by_subrank"][r] if r < len(bk["win_share_by_subrank"]) else np.nan
                         for r in range(k)] for bk in blocks], dtype=float)
    pm = pd.concat(per_msg, ignore_index=True)
    by_ch = {chn: {"n": int(len(g)), "gap12_us_median": float(g.gap12_us.median()),
                   "spread_us_median": float(g.spread_us.median()), "spread_us_p99": float(g.spread_us.quantile(0.99))}
             for chn, g in pm.groupby("channel")}
    # F3: edge IP -- within blocks that mix IPs, compare mean rank of conns by IP
    ip_rows = []
    for bk in blocks:
        if len(set(bk["rip"])) > 1:
            for ip, r in zip(bk["rip"], bk["mean_rank"]):
                ip_rows.append({"block": bk["block"], "rip": ip, "mean_rank": r})
    ip_stat = None
    if ip_rows:
        ipd = pd.DataFrame(ip_rows)
        ip_stat = {"n_mixed_blocks": int(ipd.block.nunique()),
                   "mean_rank_by_ip": ipd.groupby("rip").mean_rank.agg(["mean", "count"]).reset_index().to_dict("records")}
    Ws = [bk["kendall_W"] for bk in blocks]
    return {
        "venue": venue, "ts_source": "kernel" if use_kernel else "app", "n_blocks": len(blocks),
        "n_msgs": int(sum(bk["n_msgs"] for bk in blocks)),
        "F1_mean_spearman": float(obs), "F1_perm_p": p_perm,
        "F1_win_share_by_subrank_mean": np.nanmean(by_rank, axis=0).tolist(),
        "F2_kendall_W_median": float(np.median(Ws)), "F2_kendall_W_range": [float(min(Ws)), float(max(Ws))],
        "F2_blocks_significant": int(sum(bk["friedman_p"] < P["alpha"] for bk in blocks)),
        "F3_ip": ip_stat,
        "F4_by_channel": by_ch,
        "F4_spread_us_median": float(pm.spread_us.median()), "F4_gap12_us_median": float(pm.gap12_us.median()),
        "F5_app_kernel_winner_agreement": float(np.nanmean([bk["app_kernel_winner_agreement"] for bk in blocks]))
        if use_kernel else None,
        "blocks": blocks,
    }, pm


def verdicts(res, alpha):
    v = {}
    if res is None:
        return v
    v["F1"] = "subscribe order matters" if res["F1_perm_p"] < alpha else "no evidence subscribe order matters"
    W = res["F2_kendall_W_median"]
    v["F2"] = ("consistent within-block delivery order" if W >= 0.5 else
               "weak but consistent order" if res["F2_blocks_significant"] > res["n_blocks"] / 2 else
               "no consistent order (looks random per message)")
    return v


def run(R, P):
    from . import plots
    out = {"venues": {}}
    pms = {}
    for venue in ("coinbase", "kraken", "bitstamp", "sim"):
        r = analyze_venue(R, venue, P)
        if r is None:
            continue
        res, pm = r
        res["verdicts"] = verdicts(res, P["alpha"])
        out["venues"][venue] = res
        pms[venue] = pm
    R.save("fanout", out)
    plots.fanout_figures(R, out, pms)
    return out
