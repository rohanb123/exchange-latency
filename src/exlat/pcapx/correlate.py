"""Align application socket reads to TLS records in the pcap -- without decrypting.

The app sees reads of s_1, s_2, ... plaintext bytes; the wire carries TLS records whose
plaintext sizes are p_k = rec_len - overhead. Both streams are ordered and byte-exact, so
read i consumed exactly the records whose cumulative plaintext reaches sum(s_1..s_i).
Records the app never sees (TLS 1.3 encrypted handshake, NewSessionTicket) are skipped
by local search. Output: kernel (pcap) arrival time per read.
"""
from __future__ import annotations

import json
import os

import numpy as np
import pandas as pd

from .reader import ACK, SYN, read_pcap
from .stream import InboundStream

OVERHEAD_CANDIDATES = (17, 24, 16, 0)


def greedy_match(s: list[int], p: list[int], i: int, k: int, n_reads: int) -> int:
    """How many consecutive reads from i match exactly starting at record k (no skipping)."""
    good = 0
    for ii in range(i, min(len(s), i + n_reads)):
        acc, j = 0, k
        while acc < s[ii] and j < len(p):
            acc += p[j]
            j += 1
        if acc != s[ii]:
            break
        good += 1
        k = j
    return good


def align(s: list[int], p: list[int], start_search: int = 40, resync_search: int = 64):
    """Returns list of (matched, k_first, k_last, skipped_records) per read, and stats."""
    out = []
    # find the first app-visible record (skip encrypted handshake records etc.)
    best_k, best = 0, -1
    for k0 in range(min(start_search, len(p))):
        g = greedy_match(s, p, 0, k0, 8)
        if g > best:
            best, best_k = g, k0
    k = best_k
    skipped_total = best_k
    i = 0
    while i < len(s):
        acc, j = 0, k
        while acc < s[i] and j < len(p):
            acc += p[j]
            j += 1
        if acc == s[i] and j > k:
            out.append((True, k, j - 1, 0))
            k = j
            i += 1
            continue
        # try skipping one invisible record inside / just before the window
        done = False
        for m in range(k, min(j + 1, len(p))):
            acc2, jj = 0, k
            while acc2 < s[i] and jj < len(p):
                if jj != m:
                    acc2 += p[jj]
                jj += 1
            if acc2 == s[i] and greedy_match(s, p, i + 1, jj, 2) >= min(2, len(s) - i - 1):
                out.append((True, k if m != k else k + 1, jj - 1, 1))
                skipped_total += 1
                k = jj
                i += 1
                done = True
                break
        if done:
            continue
        # resync: mark unmatched and search for a record offset where the next reads fit
        out.append((False, -1, -1, 0))
        i += 1
        found = False
        for k2 in range(k, min(k + resync_search, len(p))):
            if i < len(s) and greedy_match(s, p, i, k2, 3) >= min(3, len(s) - i):
                k = k2
                found = True
                break
        if not found:
            # fall back: advance k by cumulative bytes of the unmatched read
            pass
    stats = {"n_reads": len(s), "matched": sum(1 for o in out if o[0]), "start_skip": best_k,
             "skipped_records": skipped_total}
    return out, stats


def parse_flows(pcap_path: str, conns: pd.DataFrame):
    """Return {conn_id: dict(records=[...], rtt_syn_ns, stats)} for the given connections."""
    by_tuple = {}
    for r in conns.itertuples():
        by_tuple[(r.rip, int(r.rport), r.lip, int(r.lport))] = r.c
    streams: dict[str, InboundStream] = {}
    syn_ts: dict[str, int] = {}
    synack_ts: dict[str, int] = {}
    pkt_in = {}
    for pk in read_pcap(pcap_path):
        key_in = (pk.src, pk.sport, pk.dst, pk.dport)
        cid = by_tuple.get(key_in)
        if cid is not None:
            if pk.flags & SYN and pk.flags & ACK:
                synack_ts.setdefault(cid, pk.ts_ns)
                streams.setdefault(cid, InboundStream(pk.seq))
                continue
            st = streams.get(cid)
            if st is not None and pk.payload:
                st.add(pk.ts_ns, pk.seq, pk.payload)
                pkt_in[cid] = pkt_in.get(cid, 0) + 1
            continue
        cid = by_tuple.get((pk.dst, pk.dport, pk.src, pk.sport))
        if cid is not None and pk.flags & SYN and not pk.flags & ACK:
            syn_ts.setdefault(cid, pk.ts_ns)
    res = {}
    for cid, st in streams.items():
        rtt = synack_ts[cid] - syn_ts[cid] if cid in syn_ts else None
        res[cid] = {"records": st.tls.records, "rtt_syn_ns": rtt, "retransmit_bytes": st.retransmit_bytes,
                    "ooo_segments": st.ooo_segments, "tls_desync": st.tls.bad, "pkts_in": pkt_in.get(cid, 0)}
    return res


def correlate_conn(reads: pd.DataFrame, records: list[tuple], tls_version: str | None):
    s = reads["nbytes"].astype(int).tolist()
    app = [r for r in records if r[0] == 0x17]
    cands = (17,) if tls_version == "TLSv1.3" else OVERHEAD_CANDIDATES
    best = None
    for ov in cands:
        p = [r[1] - ov for r in app]
        out, st = align(s[:300], p)
        if best is None or st["matched"] > best[1]:
            best = (ov, st["matched"])
    ov = best[0]
    p = [r[1] - ov for r in app]
    out, st = align(s, p)
    rows = []
    rid = reads["read_id"].to_numpy()
    tr = reads["recv_real_ns"].to_numpy()
    for idx, (ok, kf, kl, _sk) in enumerate(out):
        if ok:
            k_ts = app[kl][3]
            rows.append((int(rid[idx]), True, kf, kl, kl - kf + 1, sum(app[q][4] for q in range(kf, kl + 1)),
                         int(k_ts), int(app[kf][2]), int(tr[idx]) - int(k_ts)))
        else:
            rows.append((int(rid[idx]), False, -1, -1, 0, 0, None, None, None))
    df = pd.DataFrame(rows, columns=["read_id", "matched", "k_first", "k_last", "n_records", "n_segments",
                                     "kernel_ts_ns", "kernel_first_ns", "app_minus_kernel_ns"])
    st["overhead"] = ov
    st["n_app_records"] = len(app)
    return df, st


def run_pcap(run_id: str, data_dir: str = "data") -> dict:
    pq_dir = os.path.join(data_dir, "parquet", run_id)
    pcap = os.path.join(data_dir, "pcap", f"{run_id}.pcap")
    if not os.path.exists(pcap):
        print(f"pcap: {pcap} not found; skipping")
        return {}
    conns = pd.read_parquet(os.path.join(pq_dir, "conns.parquet"))
    reads = pd.read_parquet(os.path.join(pq_dir, "reads.parquet"))
    flows = parse_flows(pcap, conns)
    maps, recs, summary = [], [], {}
    for r in conns.itertuples():
        cid = r.c
        if cid not in flows:
            summary[cid] = {"found": False}
            continue
        f = flows[cid]
        rd = reads[reads.conn_id == cid].sort_values("read_id")
        df, st = correlate_conn(rd, f["records"], r.tls)
        df.insert(0, "conn_id", cid)
        df.insert(1, "venue", r.venue)
        maps.append(df)
        rec = pd.DataFrame(f["records"], columns=["rec_type", "rec_len", "t_first_ns", "t_last_ns", "n_segments"])
        rec.insert(0, "conn_id", cid)
        recs.append(rec)
        summary[cid] = {"found": True, "venue": r.venue, "rtt_syn_ns": f["rtt_syn_ns"],
                        "retransmit_bytes": f["retransmit_bytes"], "ooo_segments": f["ooo_segments"],
                        "tls_desync": f["tls_desync"], "match_rate": st["matched"] / max(1, st["n_reads"]), **st}
    if maps:
        m = pd.concat(maps, ignore_index=True)
        m["kernel_ts_ns"] = m["kernel_ts_ns"].astype("Int64")
        m["kernel_first_ns"] = m["kernel_first_ns"].astype("Int64")
        m["app_minus_kernel_ns"] = m["app_minus_kernel_ns"].astype("Int64")
        m.to_parquet(os.path.join(pq_dir, "read_kernel_map.parquet"), index=False)
        pd.concat(recs, ignore_index=True).to_parquet(os.path.join(pq_dir, "pcap_records.parquet"), index=False)
    tdlog = os.path.join(data_dir, "pcap", f"{run_id}.tcpdump.log")
    if os.path.exists(tdlog):
        summary["_tcpdump_log"] = open(tdlog).read()[-500:]
    with open(os.path.join(pq_dir, "pcap_summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1, default=lambda o: int(o) if isinstance(o, np.integer) else str(o))
    ok = [v["match_rate"] for v in summary.values() if isinstance(v, dict) and v.get("found")]
    print(f"pcap: {len(ok)} conns aligned, median match rate {np.median(ok) if ok else float('nan'):.4f}")
    return summary
