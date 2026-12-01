#!/usr/bin/env python3
"""Run one timed experiment (VoIP + video for 60 s, bulk TCP from t=15 s to t=45 s).

  sudo python3 emulation/run_experiment.py --label baseline
  sudo python3 emulation/run_experiment.py --label qos [--hidden-ports] [--controller-ip IP]
  sudo python3 emulation/run_experiment.py --cli
Start the Ryu controller FIRST.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import config as cfg  # noqa: E402
from topology import build_network, clear_qos, disable_offloads, setup_queues  # noqa: E402

from mininet.cli import CLI  # noqa: E402
from mininet.log import info, setLogLevel  # noqa: E402

TRAFFIC = os.path.join(HERE, "traffic.py")
GRACE = 8   # receivers keep listening this long after the senders stop


def fix_owner(path):
    uid, gid = os.environ.get("SUDO_UID"), os.environ.get("SUDO_GID")
    if uid is None:
        return
    for base, dirs, files in os.walk(path):
        for n in [base] + [os.path.join(base, x) for x in dirs + files]:
            try:
                os.chown(n, int(uid), int(gid))
            except OSError:
                pass


def run(net, args, out):
    h = {i: net.get("h%d" % i) for i in range(1, 7)}
    voip_port = cfg.HIDDEN_VOIP_PORT if args.hidden_ports else cfg.VOIP_PORT
    video_port = cfg.HIDDEN_VIDEO_PORT if args.hidden_ports else cfg.VIDEO_PORT
    dur = args.duration
    procs = []
    py = sys.executable

    def start(host, cmd, **kw):
        p = host.popen(cmd, **kw)
        procs.append(p)
        return p

    try:
        info("*** Warm-up ping (lets the switches learn MAC addresses)\n")
        net.pingAll(timeout=2)

        info("*** Starting receivers and iperf3 server\n")
        recv = []
        for host, name, port in ((h[4], "voip", voip_port), (h[5], "video", video_port)):
            recv.append(start(host, [py, TRAFFIC, "recv", "--port", str(port),
                                     "--run-time", str(dur + GRACE + 3),
                                     "--out", os.path.join(out, name + "_recv.csv")]))
        start(h[6], ["iperf3", "-s"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(3)

        info("*** t=0: VoIP + video start (%d s run, bulk %d-%d s)\n" % (dur, cfg.BULK_START, cfg.BULK_END))
        t0 = time.time()
        senders = []
        for host, dst, name, port, size, interval in (
                (h[1], h[4], "voip", voip_port, cfg.VOIP_SIZE, cfg.VOIP_INTERVAL),
                (h[2], h[5], "video", video_port, cfg.VIDEO_SIZE, cfg.VIDEO_INTERVAL)):
            senders.append(start(host, [py, TRAFFIC, "send", "--dst", dst.IP(), "--port", str(port),
                                        "--size", str(size), "--interval", str(interval),
                                        "--duration", str(dur),
                                        "--out", os.path.join(out, name + "_sent.json")]))

        time.sleep(max(0, t0 + cfg.BULK_START - time.time()))
        info("*** t=%d: bulk TCP transfer starts\n" % cfg.BULK_START)
        bulk_t0 = time.time()
        bulk_out = open(os.path.join(out, "bulk_iperf3.json"), "w")
        bulk = start(h[3], ["iperf3", "-c", h[6].IP(), "-t", str(cfg.BULK_END - cfg.BULK_START),
                            "-i", "1", "-J"], stdout=bulk_out, stderr=subprocess.DEVNULL)

        bulk.wait()
        bulk_out.close()
        info("*** t=%d: bulk transfer finished\n" % cfg.BULK_END)
        for p in senders:
            p.wait()
        info("*** senders finished, waiting for receivers\n")
        for p in recv:
            p.wait()
        time.sleep(2)   # let the controller log CONGESTION_OFF

        meta = {"label": args.label, "t0": t0, "bulk_t0": bulk_t0, "hidden_ports": args.hidden_ports,
                "duration": dur, "bulk_start": cfg.BULK_START, "bulk_end": cfg.BULK_END,
                "bottleneck_bps": cfg.BOTTLENECK_RATE_BPS}
        with open(os.path.join(out, "meta.json"), "w") as f:
            json.dump(meta, f, indent=2)
        if os.path.exists(cfg.EVENTS_CSV):
            shutil.copy(cfg.EVENTS_CSV, os.path.join(out, "controller_events.csv"))
        else:
            info("*** WARNING: %s not found (was the controller started from this project folder?)\n" % cfg.EVENTS_CSV)
        info("*** done\n")
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--controller-ip", default=cfg.CONTROLLER_IP)
    ap.add_argument("--controller-port", type=int, default=cfg.CONTROLLER_PORT)
    ap.add_argument("--hidden-ports", action="store_true", help="VoIP/video on non-standard ports")
    ap.add_argument("--duration", type=int, default=cfg.EXPERIMENT_DURATION)
    ap.add_argument("--cli", action="store_true", help="open the Mininet CLI instead of running the experiment")
    args = ap.parse_args()

    if os.geteuid() != 0:
        sys.exit("Run with sudo:  sudo python3 emulation/run_experiment.py ...")
    setLogLevel("info")
    out = os.path.join(cfg.RESULTS_DIR, args.label)
    os.makedirs(out, exist_ok=True)

    net = build_network(args.controller_ip, args.controller_port)
    try:
        net.start()
        ok = net.waitConnected(timeout=20) if hasattr(net, "waitConnected") else (time.sleep(5) or True)
        if not ok:
            sys.exit("Switches could not reach the controller. Start Ryu first (port %d)." % args.controller_port)
        info("*** Bottleneck queues on %s\n" % setup_queues(net))
        disable_offloads(net)
        if args.cli:
            CLI(net)
        else:
            run(net, args, out)
    finally:
        net.stop()
        clear_qos()
        fix_owner(cfg.RESULTS_DIR)


if __name__ == "__main__":
    main()
