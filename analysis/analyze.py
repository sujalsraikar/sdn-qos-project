#!/usr/bin/env python3
"""Compare runs: python3 analysis/analyze.py results/baseline results/qos --out results/report"""
import argparse
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

COLORS = ["tab:red", "tab:green", "tab:blue", "tab:orange", "tab:purple"]


def read_json(path):
    with open(path) as f:
        return json.load(f)


def load_run(path):
    meta = read_json(os.path.join(path, "meta.json"))
    run = {"label": os.path.basename(os.path.normpath(path)), "meta": meta}
    for cls in ("voip", "video"):
        recv_f = os.path.join(path, cls + "_recv.csv")
        if not os.path.exists(recv_f):
            raise FileNotFoundError("%s missing - the run did not finish; re-run and wait for '*** done'" % recv_f)
        df = pd.read_csv(recv_f).drop_duplicates("seq").sort_values("seq")
        df["delay_ms"] = (df.recv_ts - df.send_ts) * 1000
        df["t"] = df.send_ts - meta["t0"]
        run[cls] = {"df": df, "sent": read_json(os.path.join(path, cls + "_sent.json"))}
    run["bulk"] = None
    bf = os.path.join(path, "bulk_iperf3.json")
    try:
        j = read_json(bf)
        off = meta["bulk_t0"] - meta["t0"]
        run["bulk"] = {
            "mbps": j["end"]["sum_received"]["bits_per_second"] / 1e6,
            "series": [(off + i["sum"]["start"], i["sum"]["bits_per_second"] / 1e6) for i in j["intervals"]],
        }
    except Exception as e:  # noqa: BLE001
        print("WARNING: no usable bulk_iperf3.json in %s (%s)" % (path, e))
    ev = os.path.join(path, "controller_events.csv")
    run["events"] = pd.read_csv(ev) if os.path.exists(ev) else pd.DataFrame(columns=["time", "event", "detail"])
    run["events"]["t"] = run["events"].time - meta["t0"]
    return run


def metrics(df, sent, lo, hi):
    hi = min(hi, sent["sent"])
    sub = df[(df.seq >= lo) & (df.seq < hi)]
    expected = max(hi - lo, 1)
    d = sub.delay_ms.values
    return {
        "sent": expected, "received": len(sub),
        "avg_ms": d.mean() if len(d) else np.nan,
        "p95_ms": np.percentile(d, 95) if len(d) else np.nan,
        "max_ms": d.max() if len(d) else np.nan,
        "jitter_ms": np.abs(np.diff(d)).mean() if len(d) > 1 else np.nan,
        "loss_pct": 100.0 * (1 - len(sub) / expected),
        "pdr_pct": 100.0 * len(sub) / expected,
    }


def summarise(runs):
    rows = []
    for r in runs:
        m = r["meta"]
        for cls in ("voip", "video"):
            sent = r[cls]["sent"]
            for scope, lo, hi in (("full_run", 0, sent["sent"]),
                                  ("bulk_window", int(m["bulk_start"] / sent["interval"]),
                                   int(m["bulk_end"] / sent["interval"]))):
                rows.append({"label": r["label"], "flow": cls, "scope": scope,
                             **metrics(r[cls]["df"], sent, lo, hi)})
        if r["bulk"]:
            rows.append({"label": r["label"], "flow": "bulk", "scope": "bulk_window",
                         "throughput_mbps": r["bulk"]["mbps"]})
    return pd.DataFrame(rows)


def shade(ax, runs):
    m = runs[0]["meta"]
    ax.axvspan(m["bulk_start"], m["bulk_end"], color="grey", alpha=0.15, label="bulk transfer")


def fig_latency(runs, out):
    fig, axes = plt.subplots(2, 1, figsize=(11, 8), sharex=True)
    for ax, cls in zip(axes, ("voip", "video")):
        for i, r in enumerate(runs):
            df = r[cls]["df"]
            g = df.groupby((df.t // 0.5) * 0.5).delay_ms.mean()
            ax.plot(g.index, g.values, color=COLORS[i % 5], label=r["label"])
            for _, e in r["events"].iterrows():
                if e.event in ("CONGESTION_ON", "CONGESTION_OFF"):
                    ax.axvline(e.t, color=COLORS[i % 5], ls="--" if e.event.endswith("ON") else ":", alpha=0.8)
        shade(ax, runs)
        ax.set_yscale("log")
        ax.set_ylabel("one-way delay (ms, log)")
        ax.set_title("%s delay over time (dashed = congestion ON, dotted = OFF)" % cls.upper())
        ax.grid(alpha=0.3)
        ax.legend()
    axes[1].set_xlabel("time (s)")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig1_latency_over_time.png"), dpi=150)
    plt.close(fig)


def fig_bars(summary, runs, out):
    labels = [r["label"] for r in runs]
    fig, axes = plt.subplots(2, 3, figsize=(12, 7))
    for row, cls in enumerate(("voip", "video")):
        for col, (key, title) in enumerate((("avg_ms", "avg latency (ms)"), ("jitter_ms", "jitter (ms)"),
                                            ("loss_pct", "loss (%)"))):
            ax = axes[row][col]
            vals = [summary[(summary.label == l) & (summary.flow == cls) & (summary.scope == "bulk_window")][key].iloc[0]
                    for l in labels]
            bars = ax.bar(labels, vals, color=COLORS[:len(labels)])
            ax.bar_label(bars, fmt="%.2f")
            ax.set_title("%s %s" % (cls.upper(), title))
            ax.grid(axis="y", alpha=0.3)
    fig.suptitle("During the bulk-transfer window")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig2_metrics_bars.png"), dpi=150)
    plt.close(fig)


def fig_bulk(runs, out):
    fig, ax = plt.subplots(figsize=(10, 5))
    for i, r in enumerate(runs):
        if r["bulk"]:
            t, v = zip(*r["bulk"]["series"])
            ax.plot(t, v, marker="o", color=COLORS[i % 5], label="%s (avg %.2f Mbit/s)" % (r["label"], r["bulk"]["mbps"]))
    ax.axhline(runs[0]["meta"]["bottleneck_bps"] / 1e6, color="k", ls=":", label="bottleneck")
    ax.set_xlabel("time (s)")
    ax.set_ylabel("bulk TCP throughput (Mbit/s)")
    ax.set_title("Bulk traffic still gets the leftover bandwidth")
    ax.grid(alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig3_bulk_throughput.png"), dpi=150)
    plt.close(fig)


def fig_cdf(runs, out):
    fig, ax = plt.subplots(figsize=(8, 5))
    for i, r in enumerate(runs):
        d = np.sort(r["voip"]["df"].delay_ms.values)
        ax.plot(d, np.arange(1, len(d) + 1) / len(d), color=COLORS[i % 5], label=r["label"])
    ax.set_xscale("log")
    ax.set_xlabel("VoIP one-way delay (ms, log)")
    ax.set_ylabel("CDF")
    ax.set_title("VoIP delay distribution (whole run)")
    ax.grid(alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig4_latency_cdf.png"), dpi=150)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--out", default="results/report")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    runs = [load_run(p) for p in a.runs]
    summary = summarise(runs)
    summary.to_csv(os.path.join(a.out, "summary.csv"), index=False)
    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)
    print(summary.round(2).to_string(index=False))
    fig_latency(runs, a.out)
    fig_bars(summary, runs, a.out)
    fig_bulk(runs, a.out)
    fig_cdf(runs, a.out)
    print("\nWrote summary.csv and fig1-fig4 to", a.out)


if __name__ == "__main__":
    main()
