"""Per-venue endpoints and subscriptions (public, unauthenticated channels only)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Venue:
    name: str
    short: str
    host: str
    path: str
    subscribe: list[str] = field(default_factory=list)
    app_ping_s: float = 0.0  # 0 = no application-level ping
    port: int = 443
    cafile: str | None = None  # extra CA (simulator's self-signed cert)


def _j(o) -> str:
    return json.dumps(o, separators=(",", ":"))


VENUES: dict[str, Venue] = {
    "coinbase": Venue(
        name="coinbase",
        short="cb",
        host="ws-feed.exchange.coinbase.com",
        path="/",
        subscribe=[_j({
            "type": "subscribe",
            "product_ids": ["BTC-USD"],
            "channels": ["level2_batch", "matches", "ticker", "heartbeat"],
        })],
    ),
    "kraken": Venue(
        name="kraken",
        short="kr",
        host="ws.kraken.com",
        path="/v2",
        subscribe=[
            _j({"method": "subscribe", "params": {"channel": "book", "symbol": ["BTC/USD"], "depth": 10}}),
            _j({"method": "subscribe", "params": {"channel": "trade", "symbol": ["BTC/USD"]}}),
            _j({"method": "subscribe", "params": {"channel": "ticker", "symbol": ["BTC/USD"], "event_trigger": "bbo"}}),
        ],
        app_ping_s=10.0,
    ),
    "bitstamp": Venue(
        name="bitstamp",
        short="bs",
        host="ws.bitstamp.net",
        path="/",
        subscribe=[
            _j({"event": "bts:subscribe", "data": {"channel": "live_trades_btcusd"}}),
            _j({"event": "bts:subscribe", "data": {"channel": "order_book_btcusd"}}),
            _j({"event": "bts:subscribe", "data": {"channel": "diff_order_book_btcusd"}}),
        ],
    ),
}


def sim_venue(port: int, cafile: str) -> Venue:
    return Venue(name="sim", short="sm", host="localhost", path="/", port=port, cafile=cafile,
                 subscribe=[_j({"op": "subscribe", "streams": ["book", "trade", "heartbeat"]})])


def kraken_ping(req_id: int) -> str:
    return _j({"method": "ping", "req_id": req_id})
