"""App settings: microphones, drone types, folders and form options."""

import os
import shutil
import socket

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
# Public demo (ADD_DEMO=1): simulated audio, recording limited, nothing can be deleted
DEMO = os.environ.get("ADD_DEMO") == "1"
SIMULATION = DEMO or shutil.which("arecord") is None or os.environ.get("ADD_SIMULATION") == "1"
NODE_NAME = os.environ.get("ADD_NODE_NAME") or ("Public demo" if DEMO else socket.gethostname())

# Limits while DEMO is on (keeps disk use small when many visitors try it)
DEMO_MAX_CLIP_SEC = 5      # longest clip
DEMO_MAX_SESSION_SEC = 30  # longest session
DEMO_KEEP_FILES = 40       # newest WAV files kept per folder


# Each mic is found by searching for 'match' in the output of arecord -l

MICROPHONES = [
    {"name": "SAMSON", "match": "samson"},
    {"name": "UMIK1",  "match": "umik"},
]

CHUNK_SEC = 0.05          # seconds per audio chunk
PREROLL_SEC = 5           # seconds saved before an alert
EVIDENCE_MAX_SEC = 20 if DEMO else 120    # longest alert recording (s)
DETECTIONS_FOLDER = "detections"

# f0 / nh: blade-pass frequency (Hz) and harmonics of the simulated drone sound
DRONE_TYPES = [
    {"id": "mini2",   "name": "DJI Mini 2",      "cls": "Multirotor · micro (<250 g)",  "f0": 265, "nh": 7},
    {"id": "mini4",   "name": "DJI Mini 4 Pro",  "cls": "Multirotor · micro (<250 g)",  "f0": 240, "nh": 7},
    {"id": "mavic3",  "name": "DJI Mavic 3",     "cls": "Multirotor · small",           "f0": 180, "nh": 8},
    {"id": "matrice", "name": "DJI Matrice 300", "cls": "Multirotor · medium (industrial)", "f0": 120, "nh": 9},
    {"id": "fpv",     "name": "FPV quad",        "cls": "Multirotor · FPV / racing",    "f0": 410, "nh": 6},
    {"id": "fixed",   "name": "Fixed-wing UAV",  "cls": "Fixed-wing · propeller",       "f0": 95,  "nh": 9},
]

FLIGHT_PATTERNS = ["Hover", "Approach", "Depart", "Fly-over", "Circling",
                   "Take-off / landing", "Free flight"]
BACKGROUNDS = ["Ambient / quiet", "Wind", "Road traffic", "Speech / crowd", "Birds",
               "Aircraft / helicopter", "Machinery / generator", "Rain", "Mixed"]
ENVIRONMENTS = ["Open field", "Urban", "Suburban", "Rooftop", "Desert", "Coastal", "Indoor / hangar"]
WIND_LEVELS = ["Calm", "Light", "Moderate", "Strong"]
SAMPLE_RATES = [16000, 22050, 32000, 44100, 48000, 96000]

DEFAULT_SETTINGS = {
    "label": "Drone",
    "drone": "DJI Mini 4 Pro",
    "pattern": "Hover",
    "distance": 20,
    "altitude": 15,
    "background": "Ambient / quiet",
    "environment": "Open field",
    "wind": "Calm",
    "session_id": "S01",
    "notes": "",
    "clip_duration": 5,
    "session_value": 2,
    "session_unit": "min",
    "sample_rate": 48000,
    "folder": "dataset",
    "mics": [m["name"] for m in MICROPHONES],
    "drones": [d["name"] for d in DRONE_TYPES],
}
