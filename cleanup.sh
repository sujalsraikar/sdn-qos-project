#!/usr/bin/env bash
# Recover from an interrupted run.
sudo mn -c >/dev/null 2>&1
sudo ovs-vsctl --all destroy qos >/dev/null 2>&1
sudo ovs-vsctl --all destroy queue >/dev/null 2>&1
sudo pkill iperf3 2>/dev/null
sudo pkill -f emulation/traffic.py 2>/dev/null
echo "cleaned up"
