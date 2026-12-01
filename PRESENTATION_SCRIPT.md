# Presentation Script: Adaptive QoS-Aware SDN

**Suggested duration:** 10-12 minutes (glossary and questions are backup notes)
**Audience:** classmates or evaluators seeing the project for the first time

## Before the presentation

From the project directory, start the showcase:

```bash
python3 -m http.server 8000
```

Open `http://localhost:8000/website/`. Keep the `Recorded stats` section available for the measured results. The three Interactive testbed tabs are a browser simulation; they do not start Mininet or control Open vSwitch.

## 1. Opening: the problem (about 45 seconds)

**Say:**

> Our project studies what happens when delay-sensitive voice and video traffic compete with a large TCP file transfer on a limited-capacity network link. A normal best-effort network forwards packets without reserving service for a particular traffic class. When the shared link is overloaded, packets wait in queues, and voice and video can experience high delay and jitter.
>
> We use software-defined networking to let a controller identify traffic classes and apply different queue treatment during congestion. Our goal is to reduce voice and video delay while keeping bulk TCP throughput useful.

## 2. Explain the topology (about 1 minute)

**Point to the topology diagram. Say:**

> Mininet emulates six hosts and three Open vSwitch switches. Hosts h1, h2, and h3 generate VoIP, video, and bulk traffic. Hosts h4, h5, and h6 receive those flows. The path between switches s2 and s3 is the bottleneck, configured for 10 megabits per second.
>
> Ryu is the SDN controller. It communicates with the switches using OpenFlow 1.3. The switches form the data plane, which forwards packets. Ryu is the control plane, which learns about flows and installs forwarding rules. The QoS queues are attached to the bottleneck port on s2.

**Useful terms:**

- **Mininet:** creates virtual hosts, links, and switches for repeatable network experiments.
- **Open vSwitch (OVS):** a software switch that supports OpenFlow and traffic queues.
- **Ryu:** the controller application that observes flows and installs switch rules.
- **OpenFlow 1.3:** the protocol used by the controller to communicate forwarding instructions to switches.
- **Bottleneck:** the narrowest-capacity link on a path; here it is the 10 Mbps s2-to-s3 link.

## 3. Explain the traffic and QoS policy (about 1.5 minutes)

**Say:**

> We run each experiment for 60 seconds. VoIP and video run for the whole experiment. A TCP bulk transfer starts at second 15 and stops at second 45, so the bulk-congestion window is 30 seconds.
>
> The voice generator sends 160-byte UDP packets every 20 milliseconds. That is 50 packets per second, or about 0.064 Mbps of payload. The video generator sends 1,200-byte UDP packets every 4.8 milliseconds, which is 2 Mbps. Bulk TCP offers 10 Mbps. Together, the offered load is about 12.064 Mbps on a 10 Mbps link, so the link is overloaded during the bulk transfer.

**Show the calculation if useful:**

```text
bit rate in Mbps = packets/second x bytes/packet x 8 / 1,000,000
VoIP             = 50 x 160 x 8 / 1,000,000 = 0.064 Mbps
Video            = 1,200 x 8 / 0.0048 / 1,000,000 = 2 Mbps
Total offered    = 0.064 + 2 + 10 = 12.064 Mbps
```

**Continue:**

> We compare two modes. Baseline is a learning switch: it forwards traffic but does not apply the QoS queue policy. In QoS mode, the controller classifies flows, monitors the bottleneck, and assigns classified flows to queues when congestion is detected.
>
> The classifier first checks familiar transport ports. For flows on unfamiliar ports, it can use flow statistics such as average packet size, packets per second, and bit rate. It confirms a statistics-based classification over two polls to avoid reacting to one noisy sample. The controller polls about once per second.
>
> The real controller declares congestion after utilization is at least 80 percent for two samples. It clears congestion after utilization is at most 40 percent for five samples. During congestion it installs an OpenFlow `set_queue` action on the flow rule.

**Explain the queue map:**

| Queue | Traffic | Minimum rate | Priority when borrowing |
|---|---|---:|---:|
| 1 | VoIP | 1 Mbps | Highest |
| 2 | Video | 3 Mbps | Second |
| 3 | Bulk TCP | 5 Mbps | Third |
| 0 | Unknown / best effort | 0.5 Mbps | Lowest |

> These configured minimum rates add to 9.5 Mbps. They are minimum guarantees, not fixed maximums: each queue can borrow unused capacity, up to the link's 10 Mbps maximum. A lower priority number is served first when queues compete to borrow idle capacity.

## 4. Present the measured results (about 1.5 minutes)

**Open Recorded stats and say:**

> These values come from the completed Mininet experiments, not from the browser animation. I am comparing the 30-second bulk window because that is when the TCP transfer competes with voice and video.
>
> In baseline mode, average one-way VoIP delay was 112.44 milliseconds. With QoS it was 9.47 milliseconds, a reduction of about 91.6 percent. Video average one-way delay fell from 111.72 to 9.15 milliseconds, about a 91.8 percent reduction.
>
> The average delay improved substantially, but the 95th-percentile delay is still higher than the average: VoIP p95 changed from 147.39 to 91.93 milliseconds, and video p95 from 146.77 to 91.15 milliseconds. This shows that QoS reduced typical delay, but did not eliminate every high-delay sample.
>
> Packet loss was zero in both runs, and packet delivery was 100 percent for these generated flows. Bulk TCP receiving throughput was 7.482 Mbps in baseline and 7.479 Mbps with QoS, effectively unchanged. The result is not that QoS made TCP faster; it protected the delay-sensitive flows while preserving roughly the same bulk throughput.

**Measured values for reference:**

| Metric during bulk window | Baseline | QoS |
|---|---:|---:|
| VoIP average one-way delay | 112.44 ms | 9.47 ms |
| Video average one-way delay | 111.72 ms | 9.15 ms |
| VoIP 95th-percentile delay | 147.39 ms | 91.93 ms |
| Video 95th-percentile delay | 146.77 ms | 91.15 ms |
| VoIP jitter (analysis definition) | 20.55 ms | 2.28 ms |
| Video jitter (analysis definition) | 6.92 ms | 0.76 ms |
| VoIP / video packet loss | 0% | 0% |
| Bulk TCP receive throughput | 7.482 Mbps | 7.479 Mbps |

> In this analysis, p95 means 95 percent of measured packet delays were at or below that value. Jitter is calculated as the mean absolute change between consecutive one-way delay samples. These are results from the recorded runs on this host, not a guarantee for every network or repeated experiment.

## 5. Demonstrate the website (about 2 minutes)

### Configure SDN

**Open `Configure SDN`. Say:**

> This page lets us change the simulated traffic and policy. The defaults are 50 VoIP packets per second, 2 Mbps of video, 10 Mbps of bulk traffic, an 80 percent congestion trigger, and QoS enabled.
>
> At those settings, offered load is 12.064 Mbps on a 10 Mbps link. The interface shows the link as saturated. If I lower bulk traffic to 1.5 Mbps, the offered total becomes 3.564 Mbps, or 35.64 percent of link capacity, and the model clears congestion. If I return bulk traffic to 10 Mbps, the model crosses the trigger again.

**Demo action:** Move the bulk slider to `1.5 Mbps`, then back to `10 Mbps`. Point out the immediate status/KPI update. Toggle QoS off and on to compare the model's best-effort and QoS responses.

### Live monitor

**Open `Live monitor`. Say:**

> This animation shows the conceptual path from the source hosts, through s1, the classifying switch s2, the bottleneck, and s3 to the receiver hosts. The queue bars and event list are generated by the browser model. They illustrate the policy; they are not packet captures from a running Mininet network.

**Demo action:** Point to the 10 Mbps link, queue IDs 1, 2, and 3, the Ryu controller, and the congestion indicator. Pause and resume the simulation if useful.

### Live statistics

**Open `Live statistics`. Say:**

> The latency graph compares the baseline model with the currently selected policy. The throughput graph distinguishes estimated delivered bulk output from offered bulk load: the offered-load line is dashed, and the dotted reference is the 10 Mbps link capacity. The charts keep a rolling 60-second window, add a sample every second, and recalculate immediately when a control changes.
>
> This is a browser-side model calibrated against the saved measurements. The virtual clock and animated packets are not a live connection to the Mininet controller.

### Recorded stats

**Return to the recorded results. Say:**

> This section uses the CSV and JSON files produced by the real experiment runner. Those files feed the recorded comparison and report figures. So the website contains both an interactive teaching simulation and a separate view of measured Mininet results.

## 6. Close (about 30 seconds)

**Say:**

> To summarize, the experiment creates controlled congestion on a 10 Mbps software-defined network link. Ryu classifies flows and applies Open vSwitch HTB queues during congestion. In our recorded bulk window, average voice and video delay fell by about 92 percent, while bulk TCP throughput stayed near 7.48 Mbps and packet loss remained zero in these runs. The website makes the topology, policy, and statistics easier to demonstrate, while clearly separating simulated live behavior from measured results.

## Quick glossary

- **SDN (software-defined networking):** separates network control decisions from packet forwarding.
- **Control plane / data plane:** the controller makes decisions; switches forward packets.
- **Flow / 5-tuple:** a stream identified by source IP, destination IP, transport protocol, source port, and destination port.
- **QoS (quality of service):** traffic handling rules intended to meet different service needs.
- **HTB (Hierarchical Token Bucket):** Linux traffic control used here by OVS to shape link traffic and configure queue rates.
- **Queue guarantee:** a configured minimum service rate; it is not the same as a fixed cap.
- **Latency / one-way delay:** time between sending a packet and receiving it, measured here in milliseconds.
- **Throughput:** successfully received data rate; this project reports Mbps.
- **Packet loss:** the share of sent packets that were not received.
- **PDR (packet delivery ratio):** received packets divided by sent packets; 100 percent means all expected packets arrived in that run.
- **Jitter:** variation in delay. The project's reported value is the mean absolute difference between consecutive delay samples.
- **p95:** the 95th percentile; 95 percent of samples are no greater than this delay.

## Questions you may be asked

**Why does QoS not increase bulk TCP throughput?**

The goal is to protect voice and video delay under contention, not maximize bulk throughput. In these runs bulk throughput stayed effectively the same at about 7.48 Mbps.

**Is the live monitor connected to Mininet?**

No. The interactive controls, animation, and rolling charts use a browser-side simulation. The recorded-results section shows output from the actual Mininet runs.

**How is one-way delay measured?**

The UDP sender includes a sequence number and send timestamp in each packet. The receiver records its arrival timestamp. The emulated hosts share the same host clock, so the analysis can subtract send time from receive time.

**What happens with unknown ports?**

In QoS mode, the controller can classify an unknown flow from packet size, packet rate, and bit rate observed in flow statistics. It requires two consistent polling samples before reclassifying.

**What are the main limitations?**

This is software emulation on one host, with one configured bottleneck and a rule-based classifier. The measurements depend on host scheduling and should be repeated for stronger statistical confidence. The browser live view is illustrative and does not control a deployed network.
