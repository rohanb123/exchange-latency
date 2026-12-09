"""Shared data loading for analyses."""
from __future__ import annotations

import json
import os
from functools import cached_property

import numpy as np
import pandas as pd


class Run:
    def __init__(self, run_id: str, data_dir: str = "data"):
        self.run_id = run_id
        self.data_dir = data_dir
        self.pq = os.path.join(data_dir, "parquet", run_id)
        self.results = os.path.join(data_dir, "results", run_id)
        self.figs = os.path.join("reports", "figures", run_id)
        os.makedirs(self.results, exist_ok=True)
        os.makedirs(self.figs, exist_ok=True)

    def table(self, name: str, columns=None, filters=None) -> pd.DataFrame:
        p = os.path.join(self.pq, f"{name}.parquet")
        if not os.path.exists(p):
            return pd.DataFrame()
        return pd.read_parquet(p, columns=columns, filters=filters)

    @cached_property
    def conns(self) -> pd.DataFrame:
        c = self.table("conns")
        if len(c):
            c = c.rename(columns={"c": "conn_id"})
        return c

    @cached_property
    def kernel_map(self) -> pd.DataFrame:
        return self.table("read_kernel_map")

    @property
    def has_kernel(self) -> bool:
        km = self.kernel_map
        return len(km) > 0 and km["matched"].mean() > 0.5

    def msgs(self, venue: str | None = None, columns=None) -> pd.DataFrame:
        m = self.table("msgs", columns=columns, filters=[("venue", "==", venue)] if venue else None)
        return self.attach_kernel(m)

    def attach_kernel(self, m: pd.DataFrame) -> pd.DataFrame:
        """Add kernel_ts_ns (pcap arrival of the read) and t_best (kernel if matched, else app)."""
        if not len(m) or "read_id" not in m.columns:
            return m
        km = self.kernel_map
        if len(km):
            km2 = km[km.matched][["conn_id", "read_id", "kernel_ts_ns"]]
            m = m.merge(km2, on=["conn_id", "read_id"], how="left")
            kt = m["kernel_ts_ns"].astype("float64")  # only for null mask
            m["t_best"] = np.where(kt.notna(), m["kernel_ts_ns"].fillna(0).astype(np.int64), m["recv_real_ns"])
            m["ts_source"] = np.where(kt.notna(), "kernel", "app")
        else:
            m["kernel_ts_ns"] = pd.array([pd.NA] * len(m), dtype="Int64")
            m["t_best"] = m["recv_real_ns"]
            m["ts_source"] = "app"
        m["t_best"] = m["t_best"].astype(np.int64)
        return m

    def save(self, name: str, obj):
        from .stats import save_json
        save_json(os.path.join(self.results, f"{name}.json"), obj)

    def load_result(self, name: str):
        p = os.path.join(self.results, f"{name}.json")
        if os.path.exists(p):
            with open(p) as f:
                return json.load(f)
        return None


def first_arrivals(m: pd.DataFrame) -> pd.DataFrame:
    """Collapse identical payloads seen on several connections to their earliest arrival."""
    m = m.sort_values("t_best")
    # keys repeated within one connection (e.g. bare heartbeats) are not unique identities
    dup_in_conn = m.duplicated(["conn_id", "key"], keep=False)
    uniq = m[~dup_in_conn].drop_duplicates("key", keep="first")
    rep = m[dup_in_conn]
    if len(rep):
        # for repeated payloads keep the single best-connected stream: the conn with most messages
        best_conn = rep.groupby("conn_id").size().idxmax()
        uniq = pd.concat([uniq, rep[rep.conn_id == best_conn]])
    return uniq.sort_values("t_best")
