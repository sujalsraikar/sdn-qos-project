"""Adaptive QoS-aware Ryu controller (OpenFlow 1.3).

QOS_MODE=baseline : plain learning switch (congestion is only logged, never acted upon)
QOS_MODE=qos      : two-stage flow classifier + congestion detector + set_queue enforcement

Switch roles: s1/s3 = L2 learning only. s2 (dpid 2) = bottleneck: IP TCP/UDP traffic leaving
via the bottleneck port gets one 5-tuple flow rule per flow, which the controller classifies
and (during congestion) maps to an HTB queue with a set_queue action.
"""
import csv
import importlib.util
import os
import time

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, DEAD_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.lib import hub
from ryu.lib.packet import ethernet, ether_types, ipv4, packet, tcp, udp
from ryu.ofproto import ofproto_v1_3

_cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config.py")
_spec = importlib.util.spec_from_file_location("sdnqos_config", _cfg_path)
cfg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cfg)

PRIO_ETH = 1      # plain L2 forwarding rules
PRIO_FLOW = 10    # per-flow 5-tuple rules at the bottleneck
IDLE_ETH, IDLE_FLOW = 30, 10
TCP, UDP = 6, 17


class QosController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.qos = os.environ.get("QOS_MODE", "qos").lower() == "qos"
        self.mac_to_port = {}
        self.datapaths = {}
        self.flows = {}          # 5-tuple -> record
        self.congested = False
        self.hi_count = 0
        self.lo_count = 0
        self.last_port = None    # (tx_bytes, time)
        os.makedirs(cfg.RESULTS_DIR, exist_ok=True)
        self._ev_file = open(cfg.EVENTS_CSV, "w", newline="")
        self._ev = csv.writer(self._ev_file)
        self._ev.writerow(["time", "event", "detail"])
        self._ev_file.flush()
        self.logger.info("QoS controller started, mode=%s", "qos" if self.qos else "baseline")
        self._log("START", "mode=%s" % ("qos" if self.qos else "baseline"))
        hub.spawn(self._monitor)

    # ------------------------------------------------------------------ logging
    def _log(self, event, detail=""):
        self._ev.writerow(["%.3f" % time.time(), event, detail])
        self._ev_file.flush()
        self.logger.info("%s %s", event, detail)

    @staticmethod
    def _fdesc(key):
        src, dst, proto, sp, dp = key
        return "%s:%s->%s:%s/%s" % (src, sp, dst, dp, "tcp" if proto == TCP else "udp")

    # ------------------------------------------------------- datapath bookkeeping
    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def _state_change(self, ev):
        dp = ev.datapath
        if ev.state == MAIN_DISPATCHER:
            self.datapaths[dp.id] = dp
        elif ev.state == DEAD_DISPATCHER:
            self.datapaths.pop(dp.id, None)

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def _features(self, ev):
        dp = ev.msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser
        actions = [parser.OFPActionOutput(ofp.OFPP_CONTROLLER, ofp.OFPCML_NO_BUFFER)]
        self._add_flow(dp, 0, parser.OFPMatch(), actions, idle=0)

    def _add_flow(self, dp, priority, match, actions, idle=IDLE_ETH, command=None):
        ofp, parser = dp.ofproto, dp.ofproto_parser
        inst = [parser.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS, actions)]
        dp.send_msg(parser.OFPFlowMod(
            datapath=dp, command=command if command is not None else ofp.OFPFC_ADD,
            priority=priority, match=match, instructions=inst,
            idle_timeout=idle, hard_timeout=0,
            out_port=ofp.OFPP_ANY, out_group=ofp.OFPG_ANY))

    # ----------------------------------------------------------------- packet-in
    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in(self, ev):
        msg = ev.msg
        dp = msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser
        in_port = msg.match["in_port"]
        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocols(ethernet.ethernet)[0]
        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return
        table = self.mac_to_port.setdefault(dp.id, {})
        table[eth.src] = in_port
        out_port = table.get(eth.dst, ofp.OFPP_FLOOD)

        if out_port != ofp.OFPP_FLOOD:
            if dp.id == cfg.BOTTLENECK_DPID and out_port == cfg.BOTTLENECK_PORT:
                ip4 = pkt.get_protocol(ipv4.ipv4)
                l4 = pkt.get_protocol(tcp.tcp) or pkt.get_protocol(udp.udp)
                if ip4 and l4:      # other traffic (ICMP/ARP) is just forwarded, no rule
                    self._new_bottleneck_flow(dp, ip4, l4, out_port)
            else:
                match = parser.OFPMatch(in_port=in_port, eth_dst=eth.dst, eth_src=eth.src)
                self._add_flow(dp, PRIO_ETH, match, [parser.OFPActionOutput(out_port)])

        dp.send_msg(parser.OFPPacketOut(
            datapath=dp, buffer_id=msg.buffer_id, in_port=in_port,
            actions=[parser.OFPActionOutput(out_port)],
            data=msg.data if msg.buffer_id == ofp.OFP_NO_BUFFER else None))

    # -------------------------------------------------- bottleneck flow handling
    def _new_bottleneck_flow(self, dp, ip4, l4, out_port):
        proto = TCP if isinstance(l4, tcp.tcp) else UDP
        key = (ip4.src, ip4.dst, proto, l4.src_port, l4.dst_port)
        rec = self.flows.get(key)
        if rec is None:
            cls = self._classify_by_ports(proto, l4.src_port, l4.dst_port) if self.qos else "unknown"
            rec = {"key": key, "cls": cls, "out_port": out_port, "last": None,
                   "cand": None, "cand_n": 0, "seen": time.time()}
            self.flows[key] = rec
            if cls != "unknown":
                self._log("CLASSIFY", "%s -> %s (ports)" % (self._fdesc(key), cls))
        self._send_flow(dp, rec, dp.ofproto.OFPFC_ADD)

    def _flow_match(self, parser, key):
        src, dst, proto, sp, dp_ = key
        if proto == TCP:
            return parser.OFPMatch(eth_type=0x0800, ipv4_src=src, ipv4_dst=dst,
                                   ip_proto=TCP, tcp_src=sp, tcp_dst=dp_)
        return parser.OFPMatch(eth_type=0x0800, ipv4_src=src, ipv4_dst=dst,
                               ip_proto=UDP, udp_src=sp, udp_dst=dp_)

    def _send_flow(self, dp, rec, command):
        parser = dp.ofproto_parser
        actions = []
        if self.qos and self.congested:
            actions.append(parser.OFPActionSetQueue(cfg.QUEUE_OF_CLASS[rec["cls"]]))
        actions.append(parser.OFPActionOutput(rec["out_port"]))
        self._add_flow(dp, PRIO_FLOW, self._flow_match(parser, rec["key"]), actions,
                       idle=IDLE_FLOW, command=command)

    def _rewrite_flow(self, rec):
        dp = self.datapaths.get(cfg.BOTTLENECK_DPID)
        if dp is not None:
            self._send_flow(dp, rec, dp.ofproto.OFPFC_MODIFY_STRICT)

    # --------------------------------------------------------------- classifiers
    @staticmethod
    def _classify_by_ports(proto, sport, dport):
        ports = {sport, dport}
        if proto == UDP:
            if ports & cfg.VOIP_PORTS:
                return "voip"
            if ports & cfg.VIDEO_PORTS:
                return "video"
        elif proto == TCP and ports & cfg.BULK_TCP_PORTS:
            return "bulk"
        return "unknown"

    @staticmethod
    def _classify_by_stats(proto, avg_pkt, pps, bps):
        if proto == UDP:
            lo, hi = cfg.VOIP_PPS_RANGE
            if avg_pkt <= cfg.VOIP_MAX_PKT and lo <= pps <= hi and bps <= cfg.VOIP_MAX_BPS:
                return "voip"
            if avg_pkt > cfg.VOIP_MAX_PKT and bps >= cfg.VIDEO_MIN_BPS:
                return "video"
        elif proto == TCP and avg_pkt >= cfg.BULK_MIN_PKT and bps >= cfg.BULK_MIN_BPS:
            return "bulk"
        return None

    def _analyse(self, rec, pkts, nbytes, now):
        last, rec["last"] = rec["last"], (pkts, nbytes, now)
        if last is None:
            return
        dpk, dby, dt = pkts - last[0], nbytes - last[1], now - last[2]
        if dpk < 0 or dby < 0:           # counters were reset
            dpk, dby = pkts, nbytes
        if dt <= 0 or dpk < cfg.MIN_PKTS_PER_POLL:
            rec["cand"], rec["cand_n"] = None, 0
            return
        avg_pkt, pps, bps = dby / dpk, dpk / dt, dby * 8 / dt
        stats = "avg_pkt=%dB pps=%d kbps=%d" % (avg_pkt, pps, bps / 1000)
        proto = rec["key"][2]

        if rec["cls"] == "voip" and bps > cfg.VOIP_MAX_BPS:      # policing
            rec["cls"] = "bulk"
            self._log("POLICE", "%s claims voip but sends %d kbps -> bulk" % (self._fdesc(rec["key"]), bps / 1000))
            self._rewrite_flow(rec)
            return
        if rec["cls"] != "unknown":
            return
        cand = self._classify_by_stats(proto, avg_pkt, pps, bps)
        if cand is None:
            rec["cand"], rec["cand_n"] = None, 0
            return
        rec["cand_n"] = rec["cand_n"] + 1 if cand == rec["cand"] else 1
        rec["cand"] = cand
        if rec["cand_n"] >= cfg.CONFIRM_POLLS:
            self._log("RECLASSIFY", "%s unknown->%s (stats %s)" % (self._fdesc(rec["key"]), cand, stats))
            rec["cls"] = cand
            self._rewrite_flow(rec)

    # ------------------------------------------------------------------- monitor
    def _monitor(self):
        while True:
            hub.sleep(cfg.POLL_INTERVAL)
            dp = self.datapaths.get(cfg.BOTTLENECK_DPID)
            if dp is None:
                continue
            ofp, parser = dp.ofproto, dp.ofproto_parser
            dp.send_msg(parser.OFPPortStatsRequest(dp, 0, cfg.BOTTLENECK_PORT))
            if self.qos:
                dp.send_msg(parser.OFPFlowStatsRequest(dp, 0, ofp.OFPTT_ALL, ofp.OFPP_ANY, ofp.OFPG_ANY,
                                                       0, 0, parser.OFPMatch()))
                now = time.time()
                for k in [k for k, r in self.flows.items() if now - r["seen"] > 20]:
                    del self.flows[k]

    @set_ev_cls(ofp_event.EventOFPFlowStatsReply, MAIN_DISPATCHER)
    def _flow_stats_reply(self, ev):
        if ev.msg.datapath.id != cfg.BOTTLENECK_DPID:
            return
        now = time.time()
        for st in ev.msg.body:
            if st.priority != PRIO_FLOW:
                continue
            m = st.match
            proto = m.get("ip_proto")
            if proto == TCP:
                sp, dp_ = m.get("tcp_src"), m.get("tcp_dst")
            else:
                sp, dp_ = m.get("udp_src"), m.get("udp_dst")
            rec = self.flows.get((m.get("ipv4_src"), m.get("ipv4_dst"), proto, sp, dp_))
            if rec is not None:
                rec["seen"] = now
                self._analyse(rec, st.packet_count, st.byte_count, now)

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def _port_stats_reply(self, ev):
        if ev.msg.datapath.id != cfg.BOTTLENECK_DPID:
            return
        for st in ev.msg.body:
            if st.port_no != cfg.BOTTLENECK_PORT:
                continue
            now = time.time()
            last, self.last_port = self.last_port, (st.tx_bytes, now)
            if last is None or now <= last[1]:
                return
            util = (st.tx_bytes - last[0]) * 8 / (now - last[1]) / cfg.BOTTLENECK_RATE_BPS
            self._update_congestion(util)

    def _update_congestion(self, util):
        if util >= cfg.CONGESTION_ON_UTIL:
            self.hi_count += 1
            self.lo_count = 0
        elif util <= cfg.CONGESTION_OFF_UTIL:
            self.lo_count += 1
            self.hi_count = 0
        else:
            self.hi_count = self.lo_count = 0

        if not self.congested and self.hi_count >= cfg.CONGESTION_ON_SAMPLES:
            self.congested = True
            self._log("CONGESTION_ON", "util=%.2f" % util)
            self._rewrite_all()
        elif self.congested and self.lo_count >= cfg.CONGESTION_OFF_SAMPLES:
            self.congested = False
            self._log("CONGESTION_OFF", "util=%.2f" % util)
            self._rewrite_all()

    def _rewrite_all(self):
        if self.qos:
            for rec in list(self.flows.values()):
                self._rewrite_flow(rec)
