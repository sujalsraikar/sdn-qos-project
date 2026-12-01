"use strict";

const RUNS = [
  { id: "baseline", label: "Baseline", color: "#68d8c0" },
  { id: "qos", label: "Adaptive QoS", color: "#c8f169" },
];

const state = { run: "all", flow: "voip", window: "bulk_window", runs: [], summary: [] };
const SIM_DEFAULTS = { voicePps: 50, videoMbps: 2, bulkMbps: 10, qosEnabled: true, threshold: 80, voiceGuarantee: 1 };
const simulation = { settings: null, current: null, history: [], events: [], seconds: 0, running: true, congested: false, timer: null };
const $ = (selector) => document.querySelector(selector);

function parseCsv(text) {
  const rows = text.trim().split(/\r?\n/);
  const parseLine = (line) => {
    const cells = [];
    let value = "";
    let quoted = false;
    for (let i = 0; i < line.length; i += 1) {
      const char = line[i];
      if (char === '"' && line[i + 1] === '"' && quoted) {
        value += '"';
        i += 1;
      } else if (char === '"') {
        quoted = !quoted;
      } else if (char === "," && !quoted) {
        cells.push(value);
        value = "";
      } else {
        value += char;
      }
    }
    cells.push(value);
    return cells;
  };
  const headers = parseLine(rows.shift());
  return rows.filter(Boolean).map((line) => {
    const cells = parseLine(line);
    return Object.fromEntries(headers.map((header, index) => [header, cells[index] ?? ""]));
  });
}

async function fetchText(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path} returned HTTP ${response.status}`);
  return response.text();
}

async function fetchJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path} returned HTTP ${response.status}`);
  return response.json();
}

async function loadRun(definition) {
  const base = `../results/${definition.id}`;
  const [meta, voip, video, events, bulk] = await Promise.all([
    fetchJson(`${base}/meta.json`),
    fetchText(`${base}/voip_recv.csv`),
    fetchText(`${base}/video_recv.csv`),
    fetchText(`${base}/controller_events.csv`),
    fetchJson(`${base}/bulk_iperf3.json`),
  ]);
  return {
    ...definition,
    meta,
    voip: parseCsv(voip).map((row) => ({ t: Number(row.send_ts) - meta.t0, delay: (Number(row.recv_ts) - Number(row.send_ts)) * 1000 })),
    video: parseCsv(video).map((row) => ({ t: Number(row.send_ts) - meta.t0, delay: (Number(row.recv_ts) - Number(row.send_ts)) * 1000 })),
    events: parseCsv(events).map((row) => ({ ...row, t: Number(row.time) - meta.t0 })),
    throughput: bulk.end?.sum_received?.bits_per_second / 1e6,
  };
}

function selectedRuns() {
  return state.runs.filter((run) => state.run === "all" || run.id === state.run);
}

function currentSummary(runId, flow, scope = state.window) {
  return state.summary.find((row) => row.label === runId && row.flow === flow && row.scope === scope);
}

function formatNumber(value, digits = 1) {
  const number = Number(value);
  return Number.isFinite(number) ? number.toFixed(digits) : "—";
}

function setTopStats() {
  for (const flow of ["voip", "video"]) {
    const baseline = currentSummary("baseline", flow, "bulk_window");
    const qos = currentSummary("qos", flow, "bulk_window");
    $(`#baseline-${flow}`).textContent = formatNumber(baseline?.avg_ms);
    $(`#qos-${flow}`).textContent = formatNumber(qos?.avg_ms);
  }
}

function averageBySecond(samples, start, end) {
  const bins = new Map();
  for (const sample of samples) {
    if (!Number.isFinite(sample.t) || !Number.isFinite(sample.delay) || sample.t < start || sample.t >= end) continue;
    const second = Math.floor(sample.t);
    const bin = bins.get(second) || { sum: 0, count: 0 };
    bin.sum += sample.delay;
    bin.count += 1;
    bins.set(second, bin);
  }
  return [...bins].map(([t, bin]) => ({ t: t + 0.5, delay: bin.sum / bin.count })).sort((a, b) => a.t - b.t);
}

function svgElement(name, attrs = {}) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
  return element;
}

function readSimulationSettings() {
  return {
    voicePps: Number($("#voice-pps").value),
    videoMbps: Number($("#video-rate").value),
    bulkMbps: Number($("#bulk-rate").value),
    qosEnabled: $("#qos-enabled").checked,
    threshold: Number($("#congestion-threshold").value),
    voiceGuarantee: Number($("#voip-guarantee").value),
  };
}

function calculateSimulation(settings) {
  const capacityMbps = 10;
  const voiceMbps = settings.voicePps * 160 * 8 / 1e6;
  const videoMbps = settings.videoMbps;
  const bulkMbps = settings.bulkMbps;
  const offeredMbps = voiceMbps + videoMbps + bulkMbps;
  const utilizationPct = Math.min(100, offeredMbps / capacityMbps * 100);
  const congestionOn = utilizationPct >= settings.threshold;
  const congested = simulation.congested ? utilizationPct > 40 : congestionOn;
  const pressure = congested
    ? Math.max(0, Math.min(1, (utilizationPct - settings.threshold) / Math.max(1, 100 - settings.threshold)))
    : 0;
  const baselineVoiceMs = 2.44 + pressure * 110;
  const baselineVideoMs = 2.2 + pressure * 109.52;
  const qosVoiceMs = 3 + pressure * 6.473 / settings.voiceGuarantee;
  const qosVideoMs = 3 + pressure * 6.152;
  const effectiveVoiceMbps = Math.min(voiceMbps, capacityMbps);
  const effectiveVideoMbps = Math.min(videoMbps, Math.max(0, capacityMbps - effectiveVoiceMbps));
  const bulkThroughputMbps = Math.min(bulkMbps, Math.max(0, capacityMbps - effectiveVoiceMbps - effectiveVideoMbps) * 0.943);
  const queued = settings.qosEnabled && congested;
  return {
    qosEnabled: settings.qosEnabled,
    capacityMbps,
    voiceMbps,
    videoMbps,
    bulkMbps,
    offeredMbps,
    utilizationPct,
    congested,
    baselineVoiceMs,
    baselineVideoMs,
    currentVoiceMs: settings.qosEnabled ? qosVoiceMs : baselineVoiceMs,
    currentVideoMs: settings.qosEnabled ? qosVideoMs : baselineVideoMs,
    effectiveVoiceMbps,
    effectiveVideoMbps,
    bulkThroughputMbps,
    queues: queued
      ? { voice: voiceMbps, video: videoMbps, bulk: bulkMbps, bestEffort: 0 }
      : { voice: 0, video: 0, bulk: 0, bestEffort: offeredMbps },
  };
}

function formatClock(seconds) {
  const minutes = Math.floor(seconds / 60).toString().padStart(2, "0");
  const remainder = (seconds % 60).toString().padStart(2, "0");
  return `T+${minutes}:${remainder}`;
}

function addSimulationEvent(title, detail) {
  simulation.events.unshift({ time: simulation.seconds, title, detail });
  simulation.events = simulation.events.slice(0, 5);
}

function appendSimulationSample() {
  const current = simulation.current;
  const wave = Math.sin(simulation.seconds * 0.72);
  const sample = {
    time: simulation.seconds,
    baselineVoice: Math.max(0, current.baselineVoiceMs * (1 + wave * 0.025)),
    activeVoice: Math.max(0, current.currentVoiceMs * (1 + wave * 0.04)),
    baselineVideo: Math.max(0, current.baselineVideoMs * (1 + Math.cos(simulation.seconds * 0.61) * 0.025)),
    activeVideo: Math.max(0, current.currentVideoMs * (1 + Math.cos(simulation.seconds * 0.61) * 0.04)),
    voiceMbps: current.voiceMbps * (1 + wave * 0.015),
    videoMbps: current.videoMbps * (1 + Math.cos(simulation.seconds * 0.51) * 0.015),
    bulkMbps: current.bulkThroughputMbps * (1 + Math.sin(simulation.seconds * 0.39) * 0.02),
    bulkOfferedMbps: current.bulkMbps * (1 + Math.sin(simulation.seconds * 0.39) * 0.02),
  };
  const last = simulation.history[simulation.history.length - 1];
  if (last && last.time === sample.time) simulation.history[simulation.history.length - 1] = sample;
  else simulation.history.push(sample);
  simulation.history = simulation.history.slice(-60);
}

function updateRangeOutput(input, output, suffix, digits = 0) {
  const min = Number(input.min);
  const max = Number(input.max);
  const value = Number(input.value);
  const percent = ((value - min) / (max - min)) * 100;
  input.style.background = `linear-gradient(90deg, var(--lime) ${percent}%, #42513f ${percent}%)`;
  output.textContent = `${value.toFixed(digits)}${suffix}`;
}

function renderQueueActivity() {
  const snapshot = simulation.current;
  const rows = [
    ["voice", snapshot.queues.voice],
    ["video", snapshot.queues.video],
    ["bulk", snapshot.queues.bulk],
    ["default", snapshot.queues.bestEffort],
  ];
  for (const [key, rate] of rows) {
    $(`#queue-${key}-value`).textContent = `${Math.min(rate, 10).toFixed(2)} Mbps`;
    $(`#queue-${key}-bar`).style.width = `${Math.min(100, rate / 10 * 100)}%`;
  }
}

function renderSimulationEvents() {
  const feed = $("#sim-event-log");
  feed.replaceChildren();
  for (const event of simulation.events) {
    const item = document.createElement("div");
    item.className = "sim-event";
    const time = document.createElement("time");
    time.textContent = formatClock(event.time);
    const title = document.createElement("strong");
    title.textContent = event.title;
    const detail = document.createElement("p");
    detail.textContent = event.detail;
    item.append(time, title, detail);
    feed.append(item);
  }
}

function drawLiveChart(target, series, maxValue, ticks, threshold = null) {
  target.replaceChildren();
  const width = 720;
  const height = 245;
  const margin = { top: 13, right: 12, bottom: 32, left: 43 };
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const history = simulation.history;
  const x = (index) => margin.left + (index / Math.max(history.length - 1, 1)) * plotWidth;
  const y = (value) => margin.top + (1 - Math.max(0, Math.min(maxValue, value)) / maxValue) * plotHeight;

  for (const tick of ticks) {
    const position = y(tick);
    target.append(svgElement("line", { x1: margin.left, x2: width - margin.right, y1: position, y2: position, class: "live-grid-line" }));
    const label = svgElement("text", { x: margin.left - 8, y: position + 3, "text-anchor": "end", class: "live-axis-label" });
    label.textContent = String(tick);
    target.append(label);
  }
  if (threshold !== null) {
    const position = y(threshold);
    target.append(svgElement("line", { x1: margin.left, x2: width - margin.right, y1: position, y2: position, stroke: "#d0d5a5", "stroke-dasharray": "4 5", opacity: ".7" }));
  }
  for (const item of series) {
    const points = history.map((sample, index) => `${x(index).toFixed(1)},${y(sample[item.key]).toFixed(1)}`).join(" ");
    const line = svgElement("polyline", { points, class: "live-series", stroke: item.color });
    if (item.dash) line.setAttribute("stroke-dasharray", item.dash);
    target.append(line);
  }
  const duration = Math.max(0, history.length - 1);
  const labels = [1, 0.75, 0.5, 0.25, 0];
  labels.forEach((fraction, index) => {
    const remaining = Math.round(duration * fraction);
    const text = remaining === 0 ? "now" : `-${remaining}s`;
    const xPosition = margin.left + (index / (labels.length - 1)) * plotWidth;
    const label = svgElement("text", { x: xPosition, y: height - 8, "text-anchor": "middle", class: "live-axis-label" });
    label.textContent = text;
    target.append(label);
  });
}

function renderLiveStatistics() {
  const current = simulation.current;
  const flow = $("#live-flow-select").value;
  $("#stat-util").textContent = `${current.utilizationPct.toFixed(0)}%`;
  $("#stat-util-detail").textContent = `${current.offeredMbps.toFixed(2)} Mbps offered / 10 Mbps capacity`;
  $("#stat-voip-delay").textContent = `${current.currentVoiceMs.toFixed(1)} ms`;
  $("#stat-video-delay").textContent = `${current.currentVideoMs.toFixed(1)} ms`;
  $("#stat-voip-class").textContent = simulation.settings.qosEnabled && current.congested ? "Queue 1 · prioritized" : "Queue 0 · best effort";
  $("#stat-video-class").textContent = simulation.settings.qosEnabled && current.congested ? "Queue 2 · prioritized" : "Queue 0 · best effort";
  $("#stat-bulk-rate").textContent = `${current.bulkThroughputMbps.toFixed(2)} Mbps`;
  $("#stat-link-state").textContent = current.congested ? "Shared link congested" : "Capacity available";
  $("#stats-clock").textContent = formatClock(simulation.seconds);
  $("#stats-live-sample").textContent = formatClock(simulation.seconds);
  $("#stats-policy").textContent = simulation.settings.qosEnabled ? "ADAPTIVE QOS" : "BASELINE / BEST EFFORT";
  const latencyKey = flow === "voip" ? "Voice" : "Video";
  drawLiveChart($("#live-latency-chart"), [
    { key: `baseline${latencyKey}`, color: "#f0a176" },
    { key: `active${latencyKey}`, color: "#c8f169" },
  ], 150, [0, 50, 100, 150]);
  drawLiveChart($("#live-throughput-chart"), [
    { key: "voiceMbps", color: "#68d8c0" },
    { key: "videoMbps", color: "#70a9ff" },
    { key: "bulkMbps", color: "#f4a36f" },
    { key: "bulkOfferedMbps", color: "#d67d54", dash: "5 4" },
  ], 15, [0, 5, 10, 15], 10);
}

function renderLiveMonitor() {
  const current = simulation.current;
  const settings = simulation.settings;
  $("#monitor-util").textContent = `${current.utilizationPct.toFixed(0)}%`;
  $("#monitor-voice-rate").textContent = `${current.voiceMbps.toFixed(2)} Mbps`;
  $("#monitor-video-rate").textContent = `${current.videoMbps.toFixed(2)} Mbps`;
  $("#monitor-bulk-rate").textContent = `${current.bulkMbps.toFixed(2)} Mbps`;
  $("#monitor-policy").textContent = settings.qosEnabled ? "QOS ACTIVE" : "BASELINE MODE";
  const monitorState = $("#monitor-state");
  monitorState.classList.toggle("is-congested", current.congested);
  monitorState.replaceChildren(document.createElement("i"), document.createTextNode(current.congested ? " CONGESTED" : " NORMAL"));
  $("#panel-monitor").classList.toggle("is-congested", current.congested);
  for (const [key, rate] of [["voice", current.voiceMbps], ["video", current.videoMbps], ["bulk", current.bulkMbps]]) {
    const path = $(`#flow-${key}`);
    const active = rate > 0;
    path.classList.toggle("is-inactive", !active);
    path.style.animationDuration = `${Math.max(0.35, 2.5 / Math.max(rate, 0.2))}s`;
    const motion = path.parentElement.querySelector(`.packet-${key} animateMotion`);
    if (motion) motion.setAttribute("dur", `${Math.max(0.45, 3 / Math.max(rate, 0.2))}s`);
    $(`.packet-${key}`).style.display = active ? "" : "none";
  }
  renderQueueActivity();
  renderSimulationEvents();
}

function renderSimulation() {
  const current = simulation.current;
  $("#sim-clock").textContent = formatClock(simulation.seconds);
  $("#sim-status-label").textContent = simulation.running ? "SIMULATION RUNNING" : "SIMULATION PAUSED";
  updateRangeOutput($("#voice-pps"), $("#voice-pps-value"), " pps");
  updateRangeOutput($("#video-rate"), $("#video-rate-value"), " Mbps", 1);
  updateRangeOutput($("#bulk-rate"), $("#bulk-rate-value"), " Mbps", 1);
  updateRangeOutput($("#congestion-threshold"), $("#threshold-value"), "%");
  updateRangeOutput($("#voip-guarantee"), $("#voip-guarantee-value"), " Mbps", 1);
  const policy = simulation.settings.qosEnabled ? "Adaptive QoS enabled" : "Baseline best-effort mode";
  const pressure = current.congested ? "Congestion detected" : "Link has spare capacity";
  $("#config-feedback").textContent = `${policy} · ${pressure} · ${current.offeredMbps.toFixed(2)} Mbps offered on a 10 Mbps link.`;
  $("#pause-simulation").textContent = simulation.running ? "Pause simulation Ⅱ" : "Resume simulation ▶";
  renderLiveMonitor();
  renderLiveStatistics();
}

function recomputeSimulation(reason = "input") {
  const previous = simulation.current;
  simulation.settings = readSimulationSettings();
  simulation.current = calculateSimulation(simulation.settings);
  simulation.congested = simulation.current.congested;
  if (previous && previous.congested !== simulation.current.congested) {
    addSimulationEvent(
      simulation.current.congested ? "CONGESTION ON" : "CONGESTION OFF",
      `Link utilization ${simulation.current.utilizationPct.toFixed(0)}% · trigger ${simulation.settings.threshold}%`,
    );
  }
  if (previous && previous.qosEnabled !== simulation.settings.qosEnabled) {
    addSimulationEvent(
      simulation.settings.qosEnabled ? "QOS POLICY ENABLED" : "BASELINE POLICY ENABLED",
      simulation.settings.qosEnabled ? "Class queues are active during congestion." : "Traffic now uses best-effort forwarding.",
    );
  }
  appendSimulationSample();
  renderSimulation();
  if (reason === "change") {
    addSimulationEvent("INPUTS UPDATED", `VoIP ${simulation.settings.voicePps} pps · video ${simulation.settings.videoMbps.toFixed(1)} Mbps · bulk ${simulation.settings.bulkMbps.toFixed(1)} Mbps`);
    renderSimulationEvents();
  }
}

function setSimulationDefaults() {
  $("#voice-pps").value = SIM_DEFAULTS.voicePps;
  $("#video-rate").value = SIM_DEFAULTS.videoMbps;
  $("#bulk-rate").value = SIM_DEFAULTS.bulkMbps;
  $("#qos-enabled").checked = SIM_DEFAULTS.qosEnabled;
  $("#congestion-threshold").value = SIM_DEFAULTS.threshold;
  $("#voip-guarantee").value = SIM_DEFAULTS.voiceGuarantee;
}

function primeSimulationHistory() {
  simulation.history = [];
  for (let index = 59; index >= 0; index -= 1) {
    simulation.seconds = -index;
    appendSimulationSample();
  }
  simulation.seconds = 0;
}

function bindLabTabs() {
  const tabs = [...document.querySelectorAll("[data-lab-tab]")];
  const activate = (tab) => {
    tabs.forEach((item) => {
      const active = item === tab;
      item.classList.toggle("is-active", active);
      item.setAttribute("aria-selected", String(active));
      item.tabIndex = active ? 0 : -1;
      $(`#${item.getAttribute("aria-controls")}`).hidden = !active;
    });
  };
  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activate(tab));
    tab.addEventListener("keydown", (event) => {
      const last = tabs.length - 1;
      const next = event.key === "ArrowRight" ? (index + 1) % tabs.length
        : event.key === "ArrowLeft" ? (index + last) % tabs.length
          : event.key === "Home" ? 0
            : event.key === "End" ? last : index;
      if (next !== index) {
        event.preventDefault();
        tabs[next].focus();
        activate(tabs[next]);
      }
    });
  });
  document.querySelectorAll("[data-open-tab]").forEach((button) => {
    button.addEventListener("click", () => {
      const target = tabs.find((tab) => tab.dataset.labTab === button.dataset.openTab);
      if (target) {
        activate(target);
        target.focus();
      }
    });
  });
}

function initLiveSimulation() {
  bindLabTabs();
  setSimulationDefaults();
  simulation.events = [{ time: 0, title: "SIMULATION READY", detail: "Browser model initialized from the measured traffic profile." }];
  const rangeControls = [
    ["#voice-pps", "#voice-pps-value", " pps", 0],
    ["#video-rate", "#video-rate-value", " Mbps", 1],
    ["#bulk-rate", "#bulk-rate-value", " Mbps", 1],
    ["#congestion-threshold", "#threshold-value", "%", 0],
    ["#voip-guarantee", "#voip-guarantee-value", " Mbps", 1],
  ];
  for (const [inputSelector, outputSelector, suffix, digits] of rangeControls) {
    const input = $(inputSelector);
    input.addEventListener("input", () => recomputeSimulation());
    input.addEventListener("change", () => recomputeSimulation("change"));
    updateRangeOutput(input, $(outputSelector), suffix, digits);
  }
  $("#qos-enabled").addEventListener("change", () => recomputeSimulation("change"));
  $("#reset-simulation").addEventListener("click", () => {
    setSimulationDefaults();
    simulation.seconds = 0;
    simulation.events = [{ time: 0, title: "SIMULATION RESET", detail: "Default measured traffic and adaptive QoS settings restored." }];
    simulation.congested = false;
    recomputeSimulation();
    primeSimulationHistory();
    if (simulation.current.congested && !simulation.events.some((event) => event.title === "CONGESTION ON")) {
      addSimulationEvent("CONGESTION ON", `Link utilization ${simulation.current.utilizationPct.toFixed(0)}% · trigger ${simulation.settings.threshold}%`);
    }
    renderSimulation();
  });
  $("#pause-simulation").addEventListener("click", () => {
    simulation.running = !simulation.running;
    $("#monitor-topology").classList.toggle("is-paused", !simulation.running);
    $("#sim-status-label").textContent = simulation.running ? "SIMULATION RUNNING" : "SIMULATION PAUSED";
    $("#pause-simulation").textContent = simulation.running ? "Pause simulation Ⅱ" : "Resume simulation ▶";
  });
  $("#live-flow-select").addEventListener("change", renderLiveStatistics);
  simulation.settings = readSimulationSettings();
  simulation.current = calculateSimulation(simulation.settings);
  simulation.congested = simulation.current.congested;
  primeSimulationHistory();
  if (simulation.current.congested) {
    addSimulationEvent("CONGESTION ON", `Link utilization ${simulation.current.utilizationPct.toFixed(0)}% · trigger ${simulation.settings.threshold}%`);
  }
  renderSimulation();
  simulation.timer = window.setInterval(() => {
    if (!simulation.running) return;
    simulation.seconds += 1;
    recomputeSimulation();
  }, 1000);
}

function drawLatencyChart() {
  const svg = $("#latency-chart");
  svg.replaceChildren();
  const width = 880;
  const height = 300;
  const margin = { top: 20, right: 18, bottom: 36, left: 59 };
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const start = state.window === "bulk_window" ? 15 : 0;
  const end = state.window === "bulk_window" ? 45 : 60;
  const logMax = Math.log10(1001);
  const x = (time) => margin.left + ((time - start) / (end - start)) * plotWidth;
  const y = (delay) => margin.top + (1 - Math.log10(Math.max(0, delay) + 1) / logMax) * plotHeight;
  const ticks = [0, 1, 10, 100, 1000];

  if (state.window === "full_run") {
    svg.append(svgElement("rect", { x: x(15), y: margin.top, width: x(45) - x(15), height: plotHeight, class: "bulk-window-shade" }));
  }
  for (const tick of ticks) {
    const position = y(tick);
    svg.append(svgElement("line", { x1: margin.left, x2: width - margin.right, y1: position, y2: position, class: "chart-grid-line" }));
    const label = svgElement("text", { x: margin.left - 10, y: position + 3, "text-anchor": "end", class: "chart-axis" });
    label.textContent = String(tick);
    svg.append(label);
  }
  const xTicks = state.window === "bulk_window" ? [15, 20, 25, 30, 35, 40, 45] : [0, 10, 20, 30, 40, 50, 60];
  for (const tick of xTicks) {
    const position = x(tick);
    svg.append(svgElement("line", { x1: position, x2: position, y1: margin.top, y2: height - margin.bottom, class: "chart-grid-line", opacity: ".4" }));
    const label = svgElement("text", { x: position, y: height - 12, "text-anchor": "middle", class: "chart-axis" });
    label.textContent = String(tick);
    svg.append(label);
  }

  const yTitle = svgElement("text", { x: 15, y: height / 2, transform: `rotate(-90 15 ${height / 2})`, "text-anchor": "middle", class: "chart-axis" });
  yTitle.textContent = "DELAY · MS";
  svg.append(yTitle);

  for (const run of selectedRuns()) {
    const series = averageBySecond(run[state.flow], start, end);
    const path = series.map((point, index) => `${index === 0 ? "M" : "L"}${x(point.t).toFixed(2)},${y(point.delay).toFixed(2)}`).join(" ");
    const line = svgElement("path", { d: path, class: "chart-series", stroke: run.color });
    const title = svgElement("title");
    title.textContent = `${run.label}: one-second average delay`;
    line.append(title);
    svg.append(line);

    for (const event of run.events.filter((item) => item.event.startsWith("CONGESTION_") && item.t >= start && item.t <= end)) {
      const position = x(event.t);
      svg.append(svgElement("line", { x1: position, x2: position, y1: margin.top, y2: height - margin.bottom, class: "chart-event" }));
      const text = svgElement("text", { x: Math.min(position + 4, width - 112), y: margin.top + (event.event.endsWith("ON") ? 11 : 23), class: "chart-event-label" });
      text.textContent = `${run.id.toUpperCase()} ${event.event.replace("CONGESTION_", "")}`;
      svg.append(text);
    }
  }
  renderLegend();
  $("#chart-title").textContent = `${state.flow === "voip" ? "VoIP" : "Video"} latency over time`;
  $("#chart-window-note").textContent = state.window === "bulk_window"
    ? "Showing the bulk TCP interval · 15–45 s"
    : "Shaded region marks the bulk TCP interval · 15–45 s";
  svg.setAttribute("aria-label", `${state.flow} average one-way latency over ${state.window === "bulk_window" ? "the bulk transfer window" : "the full 60-second run"}`);
}

function renderLegend() {
  const legend = $("#chart-legend");
  legend.replaceChildren();
  for (const run of selectedRuns()) {
    const item = document.createElement("span");
    const line = document.createElement("i");
    line.style.borderColor = run.color;
    item.append(line, document.createTextNode(run.label));
    legend.append(item);
  }
  const event = document.createElement("span");
  const marker = document.createElement("i");
  marker.style.borderTop = "1px dashed #c3d29f";
  event.append(marker, document.createTextNode("Congestion event"));
  legend.append(event);
}

function renderMetricBars() {
  const target = $("#metric-bars");
  target.replaceChildren();
  const isBulkWindow = state.window === "bulk_window";
  $("#metric-window-title").textContent = isBulkWindow ? "DURING BULK TRANSFER" : "FULL 60-SECOND RUN";
  $("#table-window-title").textContent = isBulkWindow ? "BULK WINDOW" : "FULL RUN";
  const runs = selectedRuns();
  const maximum = Math.max(1, ...runs.flatMap((run) => ["voip", "video"].map((flow) => Number(currentSummary(run.id, flow)?.avg_ms) || 0)));
  for (const flow of ["voip", "video"]) {
    const row = document.createElement("div");
    row.className = "metric-row";
    const head = document.createElement("div");
    head.className = "metric-row-head";
    const name = document.createElement("span");
    name.textContent = `${flow.toUpperCase()} · AVG DELAY`;
    head.append(name);
    row.append(head);
    for (const run of runs) {
      const metric = currentSummary(run.id, flow);
      const line = document.createElement("div");
      line.className = "metric-row-head";
      const label = document.createElement("span");
      label.textContent = run.label;
      const value = document.createElement("span");
      value.textContent = `${formatNumber(metric?.avg_ms)} ms`;
      line.append(label, value);
      const rail = document.createElement("div");
      rail.className = "metric-rail";
      const fill = document.createElement("div");
      fill.className = "metric-fill";
      fill.style.backgroundColor = run.color;
      fill.style.width = `${Math.max(1, (Number(metric?.avg_ms || 0) / maximum) * 100)}%`;
      rail.append(fill);
      row.append(line, rail);
    }
    target.append(row);
  }
  const lossValues = runs.flatMap((run) => ["voip", "video"].map((flow) => Number(currentSummary(run.id, flow)?.loss_pct)));
  $("#loss-value").textContent = lossValues.length && lossValues.every((value) => value === 0) ? "0%" : `${formatNumber(Math.max(...lossValues), 1)}%`;
  const throughput = runs.map((run) => `${run.label === "Adaptive QoS" ? "QoS" : run.label} ${formatNumber(run.throughput, 2)}`).join(" · ");
  $("#throughput-value").textContent = throughput ? `${throughput} Mbps` : "—";
}

function renderEvents() {
  const target = $("#event-list");
  target.replaceChildren();
  const events = selectedRuns().flatMap((run) => run.events
    .filter((event) => ["CONGESTION_ON", "CONGESTION_OFF", "RECLASSIFY", "POLICE"].includes(event.event))
    .map((event) => ({ ...event, run })))
    .sort((a, b) => a.t - b.t);
  if (!events.length) {
    target.innerHTML = '<p class="empty-state">No classification or congestion events were logged for this selection.</p>';
    return;
  }
  for (const event of events.slice(0, 8)) {
    const item = document.createElement("div");
    item.className = "event-item";
    const time = document.createElement("time");
    time.textContent = `${event.run.label.toUpperCase()} · T+${Math.max(0, event.t).toFixed(1)} S`;
    const title = document.createElement("strong");
    title.textContent = event.event.replaceAll("_", " ");
    const detail = document.createElement("p");
    detail.textContent = event.detail || "Controller state updated";
    item.append(time, title, detail);
    target.append(item);
  }
}

function renderTable() {
  const body = $("#metrics-table");
  body.replaceChildren();
  for (const run of selectedRuns()) {
    for (const flow of ["voip", "video"]) {
      const metric = currentSummary(run.id, flow);
      const row = document.createElement("tr");
      const cells = [
        run.label,
        flow.toUpperCase(),
        `${formatNumber(metric?.avg_ms)} ms`,
        `${formatNumber(metric?.p95_ms)} ms`,
        `${formatNumber(metric?.jitter_ms)} ms`,
        `${formatNumber(metric?.loss_pct)}%`,
        "—",
      ];
      for (let index = 0; index < cells.length; index += 1) {
        const cell = document.createElement("td");
        cell.textContent = cells[index];
        if (index === 0) {
          const dot = document.createElement("i");
          dot.className = "table-run-dot";
          dot.style.backgroundColor = run.color;
          cell.prepend(dot);
        }
        row.append(cell);
      }
      body.append(row);
    }
    const bulk = document.createElement("tr");
    const bulkCells = [run.label, "BULK TCP", "—", "—", "—", "—", `${formatNumber(run.throughput, 2)} Mbps`];
    for (let index = 0; index < bulkCells.length; index += 1) {
      const cell = document.createElement("td");
      cell.textContent = bulkCells[index];
      if (index === 0) {
        const dot = document.createElement("i");
        dot.className = "table-run-dot";
        dot.style.backgroundColor = run.color;
        cell.prepend(dot);
      }
      bulk.append(cell);
    }
    body.append(bulk);
  }
}

function render() {
  drawLatencyChart();
  renderMetricBars();
  renderEvents();
  renderTable();
}

function bindControls() {
  document.querySelectorAll("[data-run]").forEach((button) => {
    button.addEventListener("click", () => {
      state.run = button.dataset.run;
      document.querySelectorAll("[data-run]").forEach((item) => {
        const active = item === button;
        item.classList.toggle("is-active", active);
        item.setAttribute("aria-pressed", String(active));
      });
      render();
    });
  });
  document.querySelectorAll("[data-flow]").forEach((button) => {
    button.addEventListener("click", () => {
      state.flow = button.dataset.flow;
      document.querySelectorAll("[data-flow]").forEach((item) => {
        const active = item === button;
        item.classList.toggle("is-active", active);
        item.setAttribute("aria-pressed", String(active));
      });
      render();
    });
  });
  $("#window-select").addEventListener("change", (event) => {
    state.window = event.target.value;
    render();
  });
}

async function init() {
  initLiveSimulation();
  bindControls();
  const status = $("#data-status");
  try {
    const [runs, summaryText] = await Promise.all([
      Promise.all(RUNS.map(loadRun)),
      fetchText("../results/report/summary.csv"),
    ]);
    state.runs = runs;
    state.summary = parseCsv(summaryText).map((row) => Object.fromEntries(
      Object.entries(row).map(([key, value]) => [key, value === "" ? null : ["sent", "received", "avg_ms", "p95_ms", "max_ms", "jitter_ms", "loss_pct", "pdr_pct", "throughput_mbps"].includes(key) ? Number(value) : value]),
    ));
    setTopStats();
    render();
    status.textContent = "Showing measured results from results/baseline and results/qos.";
  } catch (error) {
    status.classList.add("is-error");
    status.textContent = `Could not load experiment data: ${error.message}. Serve the project root over HTTP and make sure both runs and the analysis report exist.`;
    $("#event-list").innerHTML = '<p class="empty-state">Experiment event data is unavailable.</p>';
    $("#metrics-table").innerHTML = '<tr><td colspan="7">Run both experiments and generate the analysis report to populate measured metrics.</td></tr>';
  }
}

init();
