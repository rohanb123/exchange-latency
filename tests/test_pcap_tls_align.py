import random

from exlat.pcapx.correlate import align, correlate_conn, parse_flows
from exlat.pcapx.reader import ACK, PSH, SYN, read_pcap, write_pcap
from exlat.pcapx.stream import InboundStream

import pandas as pd


def rec(t, n):
    return bytes([t, 3, 3, n >> 8, n & 0xFF]) + bytes(n)


def build_stream(seed=1, isn=4_294_000_000):
    """TLS 1.3-like inbound stream. Returns (stream bytes, read sizes, group end offsets)."""
    rng = random.Random(seed)
    out = bytearray()
    out += rec(0x16, 90) + rec(0x14, 1)              # ServerHello, CCS
    for n in (40, 3000, 280, 70):                     # encrypted handshake (invisible to app)
        out += rec(0x17, n)
    reads, ends = [], []
    for g in range(400):
        if g == 2:
            out += rec(0x17, 250)                     # NewSessionTicket (invisible)
        nrec = rng.choice([1, 1, 1, 2, 3])
        size = 0
        for _ in range(nrec):
            pt = rng.choice([60, 200, 900, 5300, 16384])
            out += rec(0x17, pt + 17)
            size += pt
        reads.append(size)
        ends.append(len(out))
    return bytes(out), reads, ends


def segments(stream, isn, t0=1_000_000_000_000, seed=2):
    rng = random.Random(seed)
    segs, off, t = [], 0, t0
    while off < len(stream):
        n = min(rng.choice([1448, 1448, 1448, 600, 100]), len(stream) - off)
        t += rng.randint(1_000, 400_000)
        segs.append([t, off, stream[off:off + n]])
        off += n
    arrival = [s[0] for s in segs]
    # reorder: swap arrival times of a few neighbours
    for i in (10, 50, 200):
        segs[i][0], segs[i + 1][0] = segs[i + 1][0], segs[i][0]
    pkts = [(s[0], s[1], s[2]) for s in segs]
    pkts.append((segs[30][0] + 5_000_000, segs[30][1], segs[30][2]))  # retransmission
    pkts.sort(key=lambda x: x[0])
    return pkts, segs


def test_stream_and_alignment_exact():
    isn = 4_294_967_000  # forces 32-bit wraparound early
    stream, reads, ends = build_stream()
    pkts, segs = segments(stream, isn)
    st = InboundStream(isn)
    for ts, off, data in pkts:
        st.add(ts, (isn + 1 + off) % (1 << 32), data)
    recs = st.tls.records
    assert not st.tls.bad
    assert st.retransmit_bytes == len(segs[30][2])
    app = [r for r in recs if r[0] == 0x17]
    p = [r[1] - 17 for r in app]
    out, stats = align(reads, p)
    assert stats["matched"] == len(reads)
    # expected kernel ts per read = max arrival over segments starting before group end
    starts = [s[1] for s in segs]
    arr = [s[0] for s in segs]
    for i, (ok, kf, kl, _) in enumerate(out):
        exp = max(a for a, s0 in zip(arr, starts) if s0 < ends[i])
        assert app[kl][3] == exp


def test_end_to_end_pcap(tmp_path):
    isn = 123456
    stream, reads, ends = build_stream(seed=5)
    pkts, segs = segments(stream, isn, seed=6)
    lip, rip = "10.0.0.5", "104.18.1.1"
    frames = [(pkts[0][0] - 2_000_000, lip, 50000, rip, 443, 999, 0, SYN, b""),
              (pkts[0][0] - 1_000_000, rip, 443, lip, 50000, isn, 1000, SYN | ACK, b"")]
    for ts, off, data in pkts:
        frames.append((ts, rip, 443, lip, 50000, (isn + 1 + off) % (1 << 32), 1000, ACK | PSH, data))
    for nano, lt in ((True, 1), (False, 113)):
        path = tmp_path / f"t{lt}.pcap"
        write_pcap(str(path), frames, nano=nano, linktype=lt)
        assert sum(1 for _ in read_pcap(str(path))) == len(frames)
        conns = pd.DataFrame([{"c": "x-0001", "rip": rip, "rport": 443, "lip": lip, "lport": 50000}])
        flows = parse_flows(str(path), conns)
        assert flows["x-0001"]["rtt_syn_ns"] == 1_000_000
        rd = pd.DataFrame({"read_id": range(1, len(reads) + 1), "nbytes": reads,
                           "recv_real_ns": [pkts[-1][0] + 10] * len(reads)})
        df, st = correlate_conn(rd, flows["x-0001"]["records"], None)
        assert st["overhead"] == 17
        assert df.matched.all()
        if nano:
            assert (df.app_minus_kernel_ns >= 10).all()


def test_unmatched_read_resyncs():
    p = [100, 200, 300, 400, 500, 600, 700]
    s = [100, 999, 300, 400, 500, 600, 700]  # read 2 is corrupt
    out, st = align(s, p)
    assert out[0][0] and not out[1][0]
    assert all(o[0] for o in out[3:])
