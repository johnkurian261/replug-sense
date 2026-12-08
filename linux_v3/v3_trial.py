"""Replug Sense V3 — Sustained 50 pps Associated PHY Trial Recorder (runs in Kali).

Uses 50 pps local UDP/53 probes on `wlan0` (no scanning!) and drains
`/sys/kernel/debug/ieee80211/*/rtl8xxxu/phy_log` continuously into a JSONL
session file compatible with `evaluate_v3.py`.
"""
import argparse
import datetime as dt
import json
from pathlib import Path
import socket
import struct
import time
import uuid

from phy_status_poc import parse_rtl8188eu_phy_status

REC_FMT = "<QibBBBH6s24s32s"
REC_SIZE = struct.calcsize(REC_FMT)


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("label")
    p.add_argument("--seconds", type=float, default=30.0)
    p.add_argument("--delay", type=float, default=0.0)
    p.add_argument("--pps", type=float, default=50.0)
    p.add_argument("--iface", default="wlan0")
    p.add_argument("--gateway", required=True)
    p.add_argument("--bssid", required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--placement", default="v3_linux_assoc")
    p.add_argument("--split", choices=("train", "test"), required=True)
    p.add_argument("--out", required=True)
    args = p.parse_args()

    phylog = next(Path("/sys/kernel/debug/ieee80211").glob("*/rtl8xxxu/phy_log"), None)
    if not phylog:
        raise RuntimeError("rtl8xxxu debugfs phy_log not found")

    if args.delay > 0:
        print(f"Countdown: {args.delay}s before {args.label}...", flush=True)
        time.sleep(args.delay)

    # Drain ring buffer before trial start
    phylog.read_bytes()
    print(f"START {utc()} {args.label} ({args.seconds}s @ {args.pps} pps)", flush=True)

    period = 1.0 / args.pps
    t0 = time.perf_counter()
    deadline = t0
    req_base = bytes.fromhex("0000 0001 0000 0000 0000 00 0002 0001")
    total_recs, home_cck, home_ofdm = 0, 0, 0
    seq_gaps = 0
    prev_seq = None

    with Path(args.out).open("w", encoding="utf8", buffering=1) as f:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, 25, args.iface.encode())
            s.connect((args.gateway, 53))
            s.setblocking(False)
            while time.perf_counter() - t0 < args.seconds:
                try:
                    s.send(uuid.uuid4().bytes[:2] + req_base)
                except OSError:
                    pass
                raw = phylog.read_bytes()
                now_t = time.perf_counter() - t0
                n = len(raw) // REC_SIZE
                for i in range(n):
                    seq, tsfl, sig, mcs, flags, drv_sz, fc, addr2, rxdesc, physt = struct.unpack_from(
                        REC_FMT, raw, i * REC_SIZE
                    )
                    if prev_seq is not None and seq != prev_seq + 1:
                        seq_gaps += (seq - prev_seq - 1)
                    prev_seq = seq
                    total_recs += 1
                    if addr2.hex(":") != args.bssid or not (flags & 4) or drv_sz < 28:
                        continue
                    is_ht = bool(flags & 1)
                    is_cck = (not is_ht) and (mcs < 4)
                    phy = parse_rtl8188eu_phy_status(physt, is_cck=is_cck)
                    if is_cck:
                        home_cck += 1
                    else:
                        home_ofdm += 1
                    row = {
                        "schema": "linux_debugfs_phy_v1",
                        "phy_record_hex": raw[i*REC_SIZE:(i+1)*REC_SIZE].hex(),
                        "utc": utc(),
                        "t": now_t,
                        "seq": seq,
                        "tsf_us": tsfl,
                        "rssi_dbm": sig,
                        "rx_rate_idx": mcs,
                        "rx_ht": is_ht,
                        "bw40": bool(flags & 2),
                        "label": args.label,
                        "session": args.session,
                        "placement": args.placement,
                        "split": args.split,
                        **phy,
                    }
                    f.write(json.dumps(row) + "\n")
                deadline = max(deadline + period, time.perf_counter())
                time.sleep(max(0.0, deadline - time.perf_counter()))

    import os
    os.chmod(args.out, 0o644)
    print(
        f"END {utc()} | total={total_recs} home_ofdm={home_ofdm} ({home_ofdm/args.seconds:.1f}/s) "
        f"home_cck={home_cck} seq_gaps={seq_gaps}",
        flush=True,
    )


if __name__ == "__main__":
    main()

