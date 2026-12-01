#!/usr/bin/env python3
"""UDP traffic generator/receiver measuring true one-way delay (all hosts share one clock).

  traffic.py send --dst IP --port P --size B --interval S --duration D --out sent.json
  traffic.py recv --port P --run-time T --out recv.csv
"""
import argparse
import csv
import json
import socket
import struct
import time

HDR = struct.Struct("!Id")   # sequence number, send timestamp


def send(a):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    pad = b"\0" * max(0, a.size - HDR.size)
    start = time.time()
    end = start + a.duration
    seq = 0
    while True:
        next_t = start + seq * a.interval
        if next_t >= end:
            break
        wait = next_t - time.time()
        if wait > 0:
            time.sleep(wait)
        try:
            sock.sendto(HDR.pack(seq, time.time()) + pad, (a.dst, a.port))
        except OSError:
            pass
        seq += 1
    with open(a.out, "w") as f:
        json.dump({"sent": seq, "interval": a.interval, "size": a.size, "t0": start}, f)


def recv(a):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    sock.bind(("0.0.0.0", a.port))
    sock.settimeout(0.5)
    rows = []
    end = time.time() + a.run_time
    try:
        while time.time() < end:
            try:
                data, _ = sock.recvfrom(4096)
            except socket.timeout:
                continue
            now = time.time()
            if len(data) >= HDR.size:
                seq, ts = HDR.unpack_from(data)
                rows.append((seq, ts, now, len(data)))
    finally:
        with open(a.out, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["seq", "send_ts", "recv_ts", "size"])
            w.writerows(rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["send", "recv"])
    p.add_argument("--dst")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--size", type=int, default=160)
    p.add_argument("--interval", type=float, default=0.02)
    p.add_argument("--duration", type=float, default=60)
    p.add_argument("--run-time", type=float, default=70)
    p.add_argument("--out", required=True)
    args = p.parse_args()
    send(args) if args.mode == "send" else recv(args)
