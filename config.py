"""All tunables, shared by the controller and the emulation (stdlib only)."""
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(ROOT, "results")
EVENTS_CSV = os.path.join(RESULTS_DIR, "controller_events.csv")

# ---- controller connection -------------------------------------------------
CONTROLLER_IP = "127.0.0.1"
CONTROLLER_PORT = 6653

# ---- topology / bottleneck -------------------------------------------------
# s2 is the bottleneck switch. Its port 2 faces s3 (link order in topology.py).
BOTTLENECK_DPID = 2
BOTTLENECK_PORT = 2
BOTTLENECK_RATE_BPS = 10_000_000          # 10 Mbit/s

# ---- OVS HTB queues on the bottleneck port ---------------------------------
# queue id -> guaranteed min rate (bit/s). Every queue may borrow up to the full rate.
QUEUE_MIN_RATE_BPS = {0: 500_000, 1: 1_000_000, 2: 3_000_000, 3: 5_000_000}
# HTB priority: lower number = served first when borrowing idle bandwidth.
QUEUE_PRIORITY = {1: 1, 2: 2, 3: 3, 0: 4}
QUEUE_OF_CLASS = {"voip": 1, "video": 2, "bulk": 3, "unknown": 0}

# ---- experiment timeline (seconds) -----------------------------------------
EXPERIMENT_DURATION = 60
BULK_START = 15
BULK_END = 45

# ---- traffic profiles ------------------------------------------------------
VOIP_SIZE, VOIP_INTERVAL = 160, 0.020      # 64 kbit/s payload
VIDEO_SIZE, VIDEO_INTERVAL = 1200, 0.0048  # 2 Mbit/s payload
VOIP_PORT, VIDEO_PORT = 16384, 5004        # standard ports
HIDDEN_VOIP_PORT, HIDDEN_VIDEO_PORT = 40001, 40002

# ---- stage 1: well-known ports ---------------------------------------------
VOIP_PORTS = {5060} | set(range(16384, 16484))
VIDEO_PORTS = set(range(5004, 5010)) | {554}
BULK_TCP_PORTS = {5201, 20, 21, 22, 873}

# ---- stage 2: statistics classifier ----------------------------------------
POLL_INTERVAL = 1.0            # seconds between flow/port statistics requests
MIN_PKTS_PER_POLL = 3          # ignore flows that sent less than this in a poll
CONFIRM_POLLS = 2              # consecutive polls that must agree before reclassifying
VOIP_MAX_PKT = 300             # bytes (L2 frame) : small packets ...
VOIP_PPS_RANGE = (20, 200)     # ... at a steady packet rate  -> VoIP
VOIP_MAX_BPS = 500_000         # a "VoIP" flow above this is policed -> bulk
VIDEO_MIN_BPS = 300_000        # bigger sustained UDP -> video
BULK_MIN_PKT = 1000            # fat TCP ...
BULK_MIN_BPS = 2_000_000       # ... at high rate -> bulk

# ---- congestion detector ---------------------------------------------------
CONGESTION_ON_UTIL = 0.80
CONGESTION_ON_SAMPLES = 2
CONGESTION_OFF_UTIL = 0.40
CONGESTION_OFF_SAMPLES = 5
