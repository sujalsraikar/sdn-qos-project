"""Mininet topology + OVS HTB queue setup.

 h1,h2,h3 -- s1 -- s2 ==(10 Mbit/s, 4 HTB queues)== s3 -- h4,h5,h6
Switch-to-switch links are added first, so s2-eth1 -> s1 and s2-eth2 -> s3.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config as cfg  # noqa: E402

from mininet.net import Mininet  # noqa: E402
from mininet.node import OVSKernelSwitch, RemoteController  # noqa: E402


def build_network(controller_ip, controller_port):
    net = Mininet(controller=None, switch=OVSKernelSwitch, autoSetMacs=True)
    net.addController("c0", controller=RemoteController, ip=controller_ip, port=controller_port)
    s = {}
    for i in (1, 2, 3):
        s[i] = net.addSwitch("s%d" % i, dpid="%016x" % i, protocols="OpenFlow13")
    net.addLink(s[1], s[2])   # s1-eth1 <-> s2-eth1
    net.addLink(s[2], s[3])   # s2-eth2 <-> s3-eth1   (bottleneck)
    for i in range(1, 7):
        h = net.addHost("h%d" % i, ip="10.0.0.%d/24" % i)
        net.addLink(h, s[1] if i <= 3 else s[3])
    return net


def bottleneck_iface(net):
    s2, s3 = net.get("s2", "s3")
    link = net.linksBetween(s2, s3)[0]
    return (link.intf1 if link.intf1.node == s2 else link.intf2).name


def setup_queues(net):
    """Attach a linux-htb QoS with 4 queues to the bottleneck port of s2."""
    iface = bottleneck_iface(net)
    rate = cfg.BOTTLENECK_RATE_BPS
    cmd = ["ovs-vsctl", "--", "set", "port", iface, "qos=@newqos",
           "--", "--id=@newqos", "create", "qos", "type=linux-htb",
           "other-config:max-rate=%d" % rate]
    cmd += ["queues:%d=@q%d" % (q, q) for q in range(4)]
    for q in range(4):
        cmd += ["--", "--id=@q%d" % q, "create", "queue",
                "other-config:min-rate=%d" % cfg.QUEUE_MIN_RATE_BPS[q],
                "other-config:max-rate=%d" % rate,
                "other-config:priority=%d" % cfg.QUEUE_PRIORITY[q]]
    subprocess.check_call(cmd)
    return iface


def clear_qos():
    for what in ("qos", "queue"):
        subprocess.call(["ovs-vsctl", "--all", "destroy", what],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def disable_offloads(net):
    """TSO/GSO/GRO make packets bigger than the MTU; turn them off for honest packet sizes."""
    for node in net.hosts + net.switches:
        for intf in node.intfList():
            if intf.name != "lo":
                node.cmd("ethtool -K %s tso off gso off gro off lro off >/dev/null 2>&1" % intf.name)
