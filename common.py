"""Shared helpers: problem reporting, settings file, audio levels."""

import os
import re
import json
import math
import time
import wave
import array
import datetime
import threading
import warnings
from collections import deque

try:
    import numpy as np
except ImportError:
    np = None
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    try:
        import audioop
    except ImportError:
        audioop = None

from config import BASE_DIR, SETTINGS_FILE, DEFAULT_SETTINGS


PROBLEMS = deque(maxlen=30)
_problem_lock = threading.Lock()
_problem_seq = [0]


def log(msg):
    """Print a message, also on terminals without UTF-8."""
    msg = str(msg)
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode("ascii"), flush=True)


def report(msg):
    """Print a problem and keep it for the red bar on the pages."""
    msg = str(msg)
    stamp = datetime.datetime.now().strftime("%H:%M:%S")
    with _problem_lock:
        old = next((p for p in PROBLEMS if p["msg"] == msg), None)
        if old is not None:
            PROBLEMS.remove(old)
            old.update(time=stamp, ts=time.time(), count=old["count"] + 1)
            PROBLEMS.append(old)
            return
        _problem_seq[0] += 1
        PROBLEMS.append({"id": _problem_seq[0], "time": stamp, "ts": time.time(), "msg": msg, "count": 1})
    log("PROBLEM " + stamp + "  " + msg)


def last_problem():
    """Return the newest problem, or None."""
    with _problem_lock:
        return dict(PROBLEMS[-1]) if PROBLEMS else None


def problem_list():
    """Return all kept problems, newest first."""
    with _problem_lock:
        return [dict(p) for p in reversed(PROBLEMS)]


def now_iso(t=None):
    """Return a time as YYYY-MM-DDTHH:MM:SS."""
    d = datetime.datetime.fromtimestamp(t) if t else datetime.datetime.now()
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def safe_int(value, default, lo=None, hi=None):
    """Convert to int with a default and optional limits."""
    try:
        v = int(float(value))
    except (TypeError, ValueError):
        return default
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


def safe_float(value, default, lo=None, hi=None):
    """Convert to float with a default and optional limits."""
    try:
        v = float(value)
        if math.isnan(v) or math.isinf(v):
            return default
    except (TypeError, ValueError):
        return default
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


def clean_name(text, default):
    """Make text safe to use in a file name."""
    text = re.sub(r"[^A-Za-z0-9\-]+", "-", (text or "").strip()).strip("-")
    return text or default


def short_text(text, n=200):
    """Return text as one line, cut to n characters."""
    return re.sub(r"[\r\n]+", " ", str(text or "")).strip()[:n]


def fmt_num(v):
    """Format a number for a file name (2.5 -> 2p5)."""
    return ("%g" % v).replace(".", "p")


def resolve_folder(folder):
    """Return the absolute path of a folder (relative to the app)."""
    folder = (folder or "dataset").strip()
    if not os.path.isabs(folder):
        folder = os.path.join(BASE_DIR, folder)
    return os.path.normpath(folder)


def prune_wavs(folder, keep):
    """Delete the oldest WAV files of a folder so that at most `keep` are left."""
    try:
        wavs = sorted((e.stat().st_mtime, e.path) for e in os.scandir(folder)
                      if e.is_file() and e.name.lower().endswith(".wav"))
    except OSError:
        return
    for _, path in wavs[:max(0, len(wavs) - keep)]:
        try:
            os.remove(path)
        except OSError as e:
            report("Could not remove old demo file {}: {}".format(path, e))


def unique_path(path):
    """Return a file path that does not exist yet."""
    base, n = path[:-4], 1
    while os.path.exists(path):
        path = "{}_{}.wav".format(base, n)
        n += 1
    return path


def load_settings():
    """Load the saved Recorder form values."""
    s = dict(DEFAULT_SETTINGS)
    if not os.path.exists(SETTINGS_FILE):
        return s
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            s.update(json.load(f))
    except (OSError, ValueError) as e:
        report("Could not read settings.json, using defaults ({})".format(e))
    return s


def save_settings(s):
    """Save the Recorder form values."""
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
    except OSError as e:
        report("Could not save settings.json ({})".format(e))


def pcm_stats(data):
    """Return (sum of squares, peak, samples) of 16-bit PCM."""
    n = len(data) // 2
    if n == 0:
        return 0.0, 0, 0
    data = data[: n * 2]
    if np is not None:
        a = np.frombuffer(data, dtype="<i2").astype(np.float64)
        return float(np.dot(a, a)), int(np.max(np.abs(a))), n
    if audioop is not None:
        r = audioop.rms(data, 2)
        return float(r) * r * n, audioop.max(data, 2), n
    a = array.array("h", data)
    return float(sum(x * x for x in a)), max(abs(min(a)), abs(max(a))), n


def to_db(x):
    """Convert a 16-bit amplitude to dBFS."""
    return round(20 * math.log10(x / 32768.0), 1) if x > 0 else -120.0


def wav_info(path):
    """Return (sample rate, duration) of a WAV file."""
    try:
        with wave.open(path, "rb") as w:
            return w.getframerate(), round(w.getnframes() / float(w.getframerate()), 2)
    except Exception as e:
        log("cannot read WAV header of {}: {}".format(os.path.basename(path), e))
        return None, None
