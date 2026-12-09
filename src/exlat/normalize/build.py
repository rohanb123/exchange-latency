"""raw/<run>/*.jsonl.gz  ->  parquet/<run>/*.parquet (streaming, bounded memory)."""
from __future__ import annotations

import glob
import gzip
import json
import os

import pyarrow as pa
import pyarrow.parquet as pq

from .parse import ConnNormalizer

I64, I32, I16, F64, S, B = pa.int64(), pa.int32(), pa.int16(), pa.float64(), pa.string(), pa.bool_()

SCHEMAS = {
    "msgs": pa.schema([("venue", S), ("conn_id", S), ("msg_id", I64), ("read_id", I64), ("idx_in_read", I16),
                       ("recv_real_ns", I64), ("recv_mono_ns", I64), ("wire_bytes", I32), ("channel", S), ("kind", S),
                       ("exch_ts_ns", I64), ("exch_sem", S), ("seq", I64), ("n_items", I32), ("key", I64),
                       ("trade_id_first", I64), ("trade_id_last", I64), ("req_id", I64), ("srv_in_ns", I64),
                       ("srv_out_ns", I64)]),
    "trades": pa.schema([("venue", S), ("conn_id", S), ("msg_id", I64), ("recv_real_ns", I64), ("recv_mono_ns", I64),
                         ("exch_ts_ns", I64), ("price", F64), ("size", F64), ("side", S), ("trade_id", I64)]),
    "bbo": pa.schema([("venue", S), ("conn_id", S), ("msg_id", I64), ("recv_real_ns", I64), ("recv_mono_ns", I64),
                      ("exch_ts_ns", I64), ("bid_px", F64), ("bid_sz", F64), ("ask_px", F64), ("ask_sz", F64),
                      ("mid", F64), ("spread", F64), ("checksum_ok", B)]),
    "reads": pa.schema([("venue", S), ("conn_id", S), ("read_id", I64), ("recv_real_ns", I64), ("recv_mono_ns", I64),
                        ("nbytes", I32), ("n_msgs", I32)]),
}


class Sink:
    def __init__(self, path: str, schema: pa.Schema, chunk: int = 250_000):
        self.path, self.schema, self.chunk = path, schema, chunk
        self.rows: list[dict] = []
        self.writer = None
        self.n = 0

    def append(self, row: dict):
        self.rows.append(row)
        if len(self.rows) >= self.chunk:
            self.flush()

    def flush(self):
        if not self.rows:
            return
        cols = {f.name: [r.get(f.name) for r in self.rows] for f in self.schema}
        tbl = pa.table(cols, schema=self.schema)
        if self.writer is None:
            self.writer = pq.ParquetWriter(self.path, self.schema, compression="zstd")
        self.writer.write_table(tbl)
        self.n += len(self.rows)
        self.rows = []

    def close(self):
        self.flush()
        if self.writer is None:
            pq.write_table(pa.table({f.name: [] for f in self.schema}, schema=self.schema), self.path)
        else:
            self.writer.close()


def iter_raw(run_dir: str, venue: str):
    for f in sorted(glob.glob(os.path.join(run_dir, f"{venue}-*.jsonl.gz"))):
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            for line in fh:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue  # truncated last line after a hard kill


def build(run_id: str, data_dir: str = "data", venues=("coinbase", "kraken", "bitstamp", "sim")) -> dict:
    run_dir = os.path.join(data_dir, "raw", run_id)
    out_dir = os.path.join(data_dir, "parquet", run_id)
    os.makedirs(out_dir, exist_ok=True)
    sinks = {k: Sink(os.path.join(out_dir, f"{k}.parquet"), s) for k, s in SCHEMAS.items()}
    side = {"conns": [], "closes": [], "blocks": [], "pings": [], "loop": [], "loophist": [], "drops": [], "subs": [],
            "conn_fail": [], "meta": []}
    stats = {"checksum_ok": 0, "checksum_bad": 0, "crossed": {}}
    for venue in venues:
        norms: dict[str, ConnNormalizer] = {}
        for rec in iter_raw(run_dir, venue):
            k = rec.get("k")
            if k == "msg":
                cid = rec["c"]
                n = norms.get(cid)
                if n is None:
                    n = norms[cid] = ConnNormalizer(venue, cid, sinks)
                n.process(rec)
            elif k == "read":
                sinks["reads"].append({"venue": venue, "conn_id": rec["c"], "read_id": rec["r"], "recv_real_ns": rec["tr"],
                                       "recv_mono_ns": rec["tm"], "nbytes": rec["n"], "n_msgs": rec["nm"]})
            elif k == "conn":
                side["conns"].append({**rec, "dns": ",".join(rec.get("dns") or [])})
            elif k == "close":
                side["closes"].append({**rec, "venue": venue})
            elif k == "block":
                side["blocks"].append({"venue": venue, "block": rec["block"], "perm": json.dumps(rec["perm"]),
                                       "tr": rec["tr"], "tm": rec["tm"]})
            elif k == "ping":
                side["pings"].append({"venue": venue, "conn_id": rec["c"], "req_id": rec["req"], "t1_ns": rec["t1"]})
            elif k == "loop":
                side["loop"].append({"venue": venue, "tr": rec["tr"], "over_ns": rec["over_ns"]})
            elif k == "loophist":
                side["loophist"].append({"venue": venue, "tr": rec["tr"], "counts": json.dumps(rec["counts"])})
            elif k == "drop":
                side["drops"].append({"venue": venue, "tr": rec["tr"], "n": rec["n"]})
            elif k == "sub":
                side["subs"].append({"venue": venue, "conn_id": rec["c"], "t_sub_first": rec["t_sub"][0] if rec["t_sub"] else None})
            elif k == "conn_fail":
                side["conn_fail"].append({**rec, "venue": venue})
            elif k == "meta":
                side["meta"].append({"venue": venue, "json": json.dumps(rec)})
        for n in norms.values():
            stats["checksum_ok"] += n.checksum_ok
            stats["checksum_bad"] += n.checksum_bad
            stats["crossed"][n.conn_id] = n.book.crossed
    for s in sinks.values():
        s.close()
    import pandas as pd

    for name, rows in side.items():
        df = pd.DataFrame(rows)
        df.to_parquet(os.path.join(out_dir, f"{name}.parquet"), index=False)
    clock = os.path.join(run_dir, "clock.jsonl.gz")
    if os.path.exists(clock):
        with gzip.open(clock, "rt") as fh:
            rows = [json.loads(x) for x in fh if x.strip()]
        pd.DataFrame(rows).drop(columns=["raw"], errors="ignore").to_parquet(os.path.join(out_dir, "chrony.parquet"), index=False)
    stats["rows"] = {k: s.n for k, s in sinks.items()}
    with open(os.path.join(out_dir, "normalize_stats.json"), "w") as f:
        json.dump(stats, f, indent=1)
    print("normalize:", json.dumps(stats["rows"]), "checksum ok/bad", stats["checksum_ok"], stats["checksum_bad"])
    return stats
