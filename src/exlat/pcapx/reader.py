"""Minimal pcap reader (no scapy/dpkt): nanosecond + microsecond magics, both byte orders,
link types 0 (null), 1 (Ethernet, incl. 802.1Q), 101 (raw IP), 113 (Linux SLL), 276 (Linux SLL2).
Yields IPv4/TCP packets only."""
from __future__ import annotations

import struct
from dataclasses import dataclass

MAGICS = {
    b"\xd4\xc3\xb2\xa1": ("<", 1_000), b"\xa1\xb2\xc3\xd4": (">", 1_000),
    b"\x4d\x3c\xb2\xa1": ("<", 1), b"\xa1\xb2\x3c\x4d": (">", 1),
}

SYN, ACK, FIN, RST, PSH = 0x02, 0x10, 0x01, 0x04, 0x08


@dataclass(slots=True)
class TcpPkt:
    ts_ns: int
    src: str
    sport: int
    dst: str
    dport: int
    seq: int
    ack: int
    flags: int
    payload: bytes
    ip_len: int


def _ip(b: bytes) -> str:
    return f"{b[0]}.{b[1]}.{b[2]}.{b[3]}"


def read_pcap(path: str):
    with open(path, "rb") as f:
        gh = f.read(24)
        if len(gh) < 24 or gh[:4] not in MAGICS:
            raise ValueError("not a pcap file (pcapng is not supported; use tcpdump -w)")
        e, mult = MAGICS[gh[:4]]
        linktype = struct.unpack(e + "I", gh[20:24])[0] & 0x0FFFFFFF
        rh = struct.Struct(e + "IIII")
        while True:
            h = f.read(16)
            if len(h) < 16:
                return
            sec, frac, caplen, _wire = rh.unpack(h)
            data = f.read(caplen)
            if len(data) < caplen:
                return
            ts = sec * 1_000_000_000 + frac * mult
            # --- link layer -> IP offset
            if linktype == 1:
                eth = struct.unpack_from("!H", data, 12)[0]
                off = 14
                while eth in (0x8100, 0x88A8):
                    eth = struct.unpack_from("!H", data, off + 2)[0]
                    off += 4
                if eth != 0x0800:
                    continue
            elif linktype == 113:
                if struct.unpack_from("!H", data, 14)[0] != 0x0800:
                    continue
                off = 16
            elif linktype == 276:
                if struct.unpack_from("!H", data, 0)[0] != 0x0800:
                    continue
                off = 20
            elif linktype == 0:
                fam = struct.unpack_from("<I", data, 0)[0]
                if fam != 2 and struct.unpack_from(">I", data, 0)[0] != 2:
                    continue
                off = 4
            elif linktype in (101, 228):
                off = 0
            else:
                raise ValueError(f"unsupported linktype {linktype}")
            if len(data) < off + 20 or (data[off] >> 4) != 4:
                continue
            ihl = (data[off] & 0x0F) * 4
            ip_len = struct.unpack_from("!H", data, off + 2)[0]
            if data[off + 9] != 6:
                continue
            src = _ip(data[off + 12: off + 16])
            dst = _ip(data[off + 16: off + 20])
            t = off + ihl
            sport, dport, seq, ack, doff_flags = struct.unpack_from("!HHIIH", data, t)
            thl = (doff_flags >> 12) * 4
            flags = doff_flags & 0x3F
            pl_end = off + ip_len if ip_len else len(data)
            payload = data[t + thl: pl_end]
            yield TcpPkt(ts, src, sport, dst, dport, seq, ack, flags, payload, ip_len)


def write_pcap(path: str, packets, nano: bool = True, linktype: int = 1):
    """Test helper: packets = iterable of (ts_ns, src, sport, dst, dport, seq, ack, flags, payload)."""
    with open(path, "wb") as f:
        magic = 0xA1B23C4D if nano else 0xA1B2C3D4
        f.write(struct.pack("<IHHiIII", magic, 2, 4, 0, 0, 262144, linktype))
        for ts, src, sport, dst, dport, seq, ack, flags, payload in packets:
            tcp = struct.pack("!HHIIHHHH", sport, dport, seq, ack, (5 << 12) | flags, 65535, 0, 0)
            ip_total = 20 + len(tcp) + len(payload)
            ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, ip_total, 0, 0, 64, 6, 0,
                             bytes(int(x) for x in src.split(".")), bytes(int(x) for x in dst.split(".")))
            if linktype == 1:
                l2 = b"\x00" * 12 + b"\x08\x00"
            elif linktype == 113:
                l2 = b"\x00" * 14 + b"\x08\x00"
            else:
                l2 = b""
            frame = l2 + ip + tcp + payload
            sec, rem = divmod(ts, 1_000_000_000)
            frac = rem if nano else rem // 1000
            f.write(struct.pack("<IIII", sec, frac, len(frame), len(frame)))
            f.write(frame)
