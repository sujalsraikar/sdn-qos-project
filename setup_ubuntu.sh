#!/usr/bin/env bash
# One-time setup for Ubuntu 20.04/22.04 and Linux Mint 20/21 (needs sudo + internet).
set -e
cd "$(dirname "$0")"

echo "[1/4] Installing system packages (mininet, openvswitch, iperf3, ...)"
sudo apt-get update
echo "wireshark-common wireshark-common/install-setuid boolean false" | sudo debconf-set-selections
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
    mininet openvswitch-switch iperf3 ethtool tshark curl ca-certificates python3 net-tools
sudo systemctl enable --now openvswitch-switch 2>/dev/null || sudo service openvswitch-switch start || true

echo "[2/4] Installing uv (to get an isolated Python 3.9 for Ryu)"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi

echo "[3/4] Creating Python 3.9 venv with Ryu 4.34 + analysis libraries"
rm -rf venv
uv venv --python 3.9 venv
uv pip install --python venv/bin/python "setuptools<58" wheel pbr
uv pip install --python venv/bin/python --no-build-isolation ryu==4.34 eventlet==0.30.2 dnspython==1.16.0
uv pip install --python venv/bin/python numpy pandas matplotlib

echo "[4/4] Checking installation"
venv/bin/ryu-manager --version
python3 -c "import mininet; print('mininet python module: OK')"
sudo ovs-vsctl show >/dev/null && echo "open vSwitch: OK"
iperf3 --version | head -1
mkdir -p results
echo
echo "Setup finished. Next:  source venv/bin/activate   (see README.md)"
