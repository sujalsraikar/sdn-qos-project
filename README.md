# Adaptive QoS-Aware SDN Controller: VoIP/Video over Bulk Traffic

Mininet + Ryu (OpenFlow 1.3) + Open vSwitch HTB queues.

```
 h1 (VoIP)  --+                                   +-- h4 (VoIP server)   UDP 160 B / 20 ms
 h2 (Video) --+-- s1 ---- s2 ==== 10 Mbit/s ==== s3 --+-- h5 (Video server) UDP 1200 B / 4.8 ms
 h3 (Bulk)  --+          (4 HTB queues)            +-- h6 (Bulk server)  iperf3 TCP
                 Ryu controller 127.0.0.1:6653
```
Experiment: VoIP + video run 60 s; a bulk TCP transfer runs from t=15 s to t=45 s and saturates the bottleneck.
Run it once with a plain learning switch (**baseline**) and once with the adaptive controller (**qos**), then compare.

## Install (Ubuntu 22.04 / Linux Mint 21, one time, ~10 min)
```bash
git clone https://github.com/sujalsraikar/sdn-qos-project.git
cd sdn-qos-project
bash setup_ubuntu.sh
```

## Run (two terminals, both inside sdn-qos-project/)
**Baseline**
```bash
# Terminal 1
source venv/bin/activate
QOS_MODE=baseline ryu-manager controller/qos_controller.py
# Terminal 2 (after Ryu prints "loading app ...")
sudo python3 emulation/run_experiment.py --label baseline
```
Wait for `*** done` (~75 s), then Ctrl+C in Terminal 1.

**QoS**
```bash
# Terminal 1
source venv/bin/activate
QOS_MODE=qos ryu-manager controller/qos_controller.py
# Terminal 2
sudo python3 emulation/run_experiment.py --label qos
```
Wait for `*** done`, then Ctrl+C in Terminal 1. If a run is interrupted: `bash cleanup.sh`.

**Analyse**
```bash
source venv/bin/activate
python3 analysis/analyze.py results/baseline results/qos --out results/report
```
Output in `results/report/`: `summary.csv`, `fig1_latency_over_time.png`, `fig2_metrics_bars.png`,
`fig3_bulk_throughput.png`, `fig4_latency_cdf.png`. Report the numbers you measure.

## Web showcase
Start the showcase from the project root:
```bash
python3 -m http.server 8000
```
Open [http://localhost:8000/website/](http://localhost:8000/website/). The Interactive testbed has three views: configure traffic/controller settings, watch an animated network monitor, and inspect live simulated stats. The stats charts roll over a 60-second sample window, add a point every second, and update immediately when traffic or policy controls change. Controls affect a browser-side model only; they do not reconfigure OVS, start Mininet, or change project files. The Recorded stats section loads CSV/JSON outputs from completed runs; finish both experiments and analysis to populate it. Stop the local server with Ctrl+C.

## Presentation guide
[`PRESENTATION_SCRIPT.md`](./PRESENTATION_SCRIPT.md) provides a speaker-ready walkthrough of the topology, controller, QoS queues, measured results, website demo, numerical calculations, glossary, and common questions.

## Optional experiments
```bash
# only the statistics classifier can recognise these (ports 40001/40002)
sudo python3 emulation/run_experiment.py --label qos_hidden --hidden-ports   # controller in qos mode
grep RECLASSIFY results/qos_hidden/controller_events.csv

sudo python3 emulation/run_experiment.py --cli     # Mininet shell (controller running)
```
Inspect (while a run is active, third terminal):
```bash
sudo ovs-ofctl -O OpenFlow13 dump-flows s2     # look for actions=set_queue:1,output:2
sudo ovs-vsctl list queue
sudo tc -s class show dev s2-eth2
```
Tune thresholds, rates and queue shares in `config.py` and re-run for sensitivity analysis.

## How the controller works
1. **Learn**: L2 learning on s1/s2/s3.
2. **Classify, stage 1**: first packet of each flow at s2 -> class from well-known ports (VoIP UDP 5060/16384-16483, video UDP 5004-5009/554, bulk TCP 5201/20/21/22/873).
3. **Classify, stage 2**: every second, flow statistics give avg packet size, packets/s, bit/s. Unlabelled small steady UDP -> VoIP, bigger sustained UDP -> video, fat TCP -> bulk. A flow claiming VoIP but sending > 500 kbit/s is policed (demoted to bulk).
4. **Detect congestion**: port statistics of s2's bottleneck port every second; utilisation >= 80 % for 2 samples -> congestion; <= 40 % for 5 samples -> normal.
5. **Enforce**: during congestion each flow rule is rewritten with `set_queue` (VoIP->1, video->2, bulk->3, unknown->0). HTB queues have guaranteed minimum rates, strict priority when borrowing.
6. **Log**: `results/controller_events.csv` (copied into `results/<label>/` by the runner).
In `baseline` mode, steps 2, 3 and 5 are off (congestion is still logged so the graphs have markers).

## Troubleshooting
| Symptom | Fix |
|---|---|
| `Switches could not reach the controller` | Start Ryu first; check port 6653 is free: `sudo ss -ltnp | grep 6653` |
| `ImportError ... ALREADY_HANDLED` / eventlet `is_timeout` | Not in the venv: `source venv/bin/activate` |
| `ovs-vsctl ... database connection failed` | `sudo systemctl restart openvswitch-switch` |
| `RTNETLINK answers: File exists` / stale interfaces | `bash cleanup.sh` |
| Baseline and QoS look the same | Check `sudo tc class show dev s2-eth2` shows 4+ classes; `dump-flows s2` shows `set_queue` during bulk; controller log has `CONGESTION_ON`; `bulk_iperf3.json` shows ~9-10 Mbit/s |
| No `CONGESTION_ON` | Lower `CONGESTION_ON_UTIL` in `config.py` (e.g. 0.6) |
| `FileNotFoundError ... voip_recv.csv` | Run did not finish: re-run and wait for `*** done` |
| Slow/noisy results | Plug in the charger, close other apps |
| `controller_events.csv not found` warning | Start Ryu from inside the project folder |

## Files
```
config.py                    all tunables
controller/qos_controller.py Ryu app
emulation/topology.py        Mininet topology + OVS HTB queues
emulation/traffic.py         UDP VoIP/video generator + receiver (one-way delay)
emulation/run_experiment.py  runs one timed experiment -> results/<label>/
analysis/analyze.py          summary table + graphs
setup_ubuntu.sh / cleanup.sh install / recover
```

## Limitations (mention in your report)
- Emulation, not hardware; absolute numbers depend on the host.
- Rule-based classification (ports + flow statistics), no DPI/ML.
- QoS is enforced on one bottleneck port only.
- OVS HTB queues are used; OpenFlow meters / DSCP are possible extensions.
- Detection takes ~2-3 s (poll interval x samples), visible as a short spike on fig1.
- A custom UDP generator is used instead of D-ITG (no compilation, true one-way delay on a shared clock).
