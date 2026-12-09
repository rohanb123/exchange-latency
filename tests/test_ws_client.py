import asyncio

import pytest
from websockets.asyncio.server import serve

from exlat import wsframe
from exlat.capture.protocol import FeedProtocol


def test_frame_roundtrip_sizes():
    for n in (0, 5, 125, 126, 1000, 65535, 65536, 70000):
        payload = bytes(range(256)) * (n // 256 + 1)
        payload = payload[:n]
        key = wsframe.make_key()
        p = wsframe.ClientParser(key)
        p.open = True
        fr = wsframe.encode_server_frame(wsframe.OP_BIN, payload)
        hl = 2 if n < 126 else 4 if n < 65536 else 10
        assert len(fr) == hl + n
        ev = p.feed(fr[:3]) + p.feed(fr[3:])
        assert ev == [("msg", wsframe.OP_BIN, payload, hl + n)]


def test_fragmented_and_control_interleaved():
    p = wsframe.ClientParser(b"k")
    p.open = True
    data = (wsframe.encode_server_frame(wsframe.OP_TEXT, b"ab", fin=False)
            + wsframe.encode_server_frame(wsframe.OP_PING, b"x")
            + wsframe.encode_server_frame(wsframe.OP_CONT, b"cd", fin=True))
    ev = p.feed(data)
    assert ev[0] == ("ping", b"x")
    assert ev[1] == ("msg", wsframe.OP_TEXT, b"abcd", 4 + 4)


def test_client_masking_roundtrip():
    key = b"\x01\x02\x03\x04"
    fr = wsframe.encode_frame(wsframe.OP_TEXT, b"hello", key)
    p = wsframe.ClientParser(b"k")
    p.open = True
    assert p.feed(fr) == [("msg", wsframe.OP_TEXT, b"hello", 2 + 4 + 5)]


def test_handshake_rejects_bad_accept():
    p = wsframe.ClientParser(wsframe.make_key())
    with pytest.raises(wsframe.HandshakeError):
        p.feed(b"HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: nope\r\n\r\n")


N_BURST = 200
BIG = "x" * 200_000


async def _server(ws):
    sub = await ws.recv()
    assert "subscribe" in sub
    # burst of small messages back to back
    for i in range(N_BURST):
        await ws.send(f'{{"i":{i}}}')
    # one large message, sent fragmented
    await ws.send(iter([BIG[:100_000], BIG[100_000:]]))
    pong_waiter = await ws.ping(b"p1")
    await asyncio.wait_for(pong_waiter, 5)
    await ws.send('{"done":true,"pong_ok":true}')
    await asyncio.sleep(0.2)


def test_feedprotocol_loopback():
    async def main():
        async with serve(_server, "127.0.0.1", 0, compression=None, max_size=None) as srv:
            port = srv.sockets[0].getsockname()[1]
            out = []
            loop = asyncio.get_running_loop()

            def on_open(p):
                p.send_text('{"type":"subscribe"}')

            tr, proto = await loop.create_connection(
                lambda: FeedProtocol("t-0001", "127.0.0.1", "/", out.append, on_open), "127.0.0.1", port)
            await asyncio.wait_for(proto.closed, 10)
            return out

    out = asyncio.run(main())
    reads = [o for o in out if o[0] == "read"]
    msgs = [o for o in out if o[0] == "msg"]
    payloads = [m[8].decode() for m in msgs]
    # (a) all messages in order
    assert payloads[:N_BURST] == [f'{{"i":{i}}}' for i in range(N_BURST)]
    assert payloads[N_BURST] == BIG
    assert payloads[-1] == '{"done":true,"pong_ok":true}'  # (e) pong answered (server waited on it)
    # (b) idx_in_read increases within a read
    by_read = {}
    for m in msgs:
        by_read.setdefault(m[2], []).append(m[3])
    for idxs in by_read.values():
        assert idxs == list(range(len(idxs)))
    # (c) wire bytes = header + payload
    for m in msgs[:N_BURST]:
        assert m[7] == 2 + len(m[8])
    # two 100k fragments need 10-byte headers; websockets ends with an empty FIN continuation frame
    assert msgs[N_BURST][7] == 2 * (10 + 100_000) + 2
    # (d) timestamps non-decreasing per connection, read sums consistent
    trs = [r[3] for r in reads]
    tms = [r[4] for r in reads]
    assert tms == sorted(tms)
    assert sum(r[6] for r in reads) == len(msgs)
    assert reads[0][6] == 0 or reads[0][5] > 0  # first read carries the HTTP 101 response
