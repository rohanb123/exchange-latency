"""Clock quality (chrony), Kraken NTP-style offsets, and feed latency floors / excess jitter."""
from __future__ import annotations

import numpy as np
import pandas as pd


def ntp_offset(t1, t2, t3, t4):
    """offset = remote - local; rtt excludes server hold time."""
    t1, t2, t3, t4 = (np.asarray(x, dtype=np.int64) for x in (t1, t2, t3, t4))
    off = ((t2 - t1) + (t3 - t4)) / 2.0
    rtt = (t4 - t1) - (t3 - t2)
    return off, rtt


def min_rtt_per_window(t_ns, off, rtt, window_s=300):
    df = pd.DataFrame({"t": t_ns, "off": off, "rtt": rtt})
    df["w"] = (df.t - df.t.min()) // int(window_s * 1e9)
    idx = df.groupby("w").rtt.idxmin()
    return df.loc[idx].reset_index(drop=True)


def kraken_offsets(R):
    pings = R.table("pings")
    m = R.msgs("kraken", columns=["venue", "conn_id", "read_id", "recv_real_ns", "channel", "req_id", "srv_in_ns", "srv_out_ns"])
    if not len(pings) or not len(m):
        return None
    pong = m[(m.channel == "pong") & m.srv_in_ns.notna()]
    j = pings.merge(pong, on=["conn_id", "req_id"], how="inner")
    if not len(j):
        return None
    off, rtt = ntp_offset(j.t1_ns, j.srv_in_ns, j.srv_out_ns, j.recv_real_ns)
    best = min_rtt_per_window(j.recv_real_ns.to_numpy(), off, rtt)
    hold = (j.srv_out_ns - j.srv_in_ns).to_numpy() / 1e3
    return {
        "n": int(len(j)),
        "offset_ms_minrtt_median": float(best.off.median() / 1e6),
        "offset_ms_minrtt_range": [float(best.off.min() / 1e6), float(best.off.max() / 1e6)],
        "rtt_ms_min": float(np.min(rtt) / 1e6), "rtt_ms_median": float(np.median(rtt) / 1e6),
        "error_bound_ms": float(best.rtt.median() / 2e6),
        "server_hold_us_median": float(np.median(hold)),
        "series": best[["t", "off", "rtt"]].to_dict("list"),
    }


def chrony_summary(R):
    c = R.table("chrony")
    if not len(c) or "sys_offset_s" not in c.columns:
        return None
    c = c[c.k == "chrony"]
    return {
        "n": int(len(c)), "ref": str(c.ref_name.mode().iat[0]) if "ref_name" in c else None,
        "stratum": int(c.stratum.mode().iat[0]),
        "abs_sys_offset_us_p50": float(c.sys_offset_s.abs().median() * 1e6),
        "abs_sys_offset_us_max": float(c.sys_offset_s.abs().max() * 1e6),
        "rms_offset_us_median": float(c.rms_offset_s.median() * 1e6),
        "root_dispersion_ms_p99": float(c.root_dispersion_s.quantile(0.99) * 1e3),
        "root_delay_ms_median": float(c.root_delay_s.median() * 1e3),
        "freq_ppm_median": float(c.freq_ppm.median()),
        "unsynced_samples": int((c.stratum >= 16).sum()),
    }


def latency(R, kraken_off_ms):
    out = []
    for venue in ("coinbase", "kraken", "bitstamp"):
        m = R.msgs(venue, columns=["venue", "conn_id", "read_id", "recv_real_ns", "channel", "exch_ts_ns", "exch_sem"])
        if not len(m):
            continue
        m = m[m.exch_ts_ns.notna()]
        for (ch, sem), g in m.groupby(["channel", "exch_sem"]):
            if len(g) < 200:
                continue
            L = (g.t_best.to_numpy(np.int64) - g.exch_ts_ns.to_numpy(np.int64)) / 1e6
            w = (g.t_best.to_numpy(np.int64) - g.t_best.min()) // int(300e9)
            floors = pd.Series(L).groupby(w).quantile(0.001)
            floor_by_row = floors.reindex(w).to_numpy()
            ex = L - floor_by_row
            row = {"venue": venue, "channel": ch, "exch_sem": sem, "n": int(len(g)),
                   "L_raw_ms": {q: float(np.quantile(L, float(q))) for q in ("0.001", "0.5", "0.99")},
                   "floor_ms_median": float(floors.median()), "floor_ms_range": float(floors.max() - floors.min()),
                   "excess_ms": {q: float(np.quantile(ex, float(q))) for q in ("0.5", "0.9", "0.99", "0.999")}}
            if venue == "kraken" and kraken_off_ms is not None:
                # local clock = remote - offset  =>  true one-way = L_raw + offset
                row["one_way_ms_p50_offset_corrected"] = float(np.median(L) + kraken_off_ms)
            out.append(row)
    return out


def run(R, P):
    from . import plots
    ko = kraken_offsets(R)
    res = {"chrony": chrony_summary(R), "kraken_ntp": ko,
           "latency": latency(R, ko["offset_ms_minrtt_median"] if ko else None)}
    R.save("clock", res)
    plots.clock_figures(R, res)
    return res
