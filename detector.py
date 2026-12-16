"""Drone detector: alerts, alert audio and alerts_log.csv."""

import os
import csv
import time
import wave
import random
import datetime
import threading
from collections import deque

from config import DRONE_TYPES, DETECTIONS_FOLDER, EVIDENCE_MAX_SEC
from common import report, now_iso, clean_name, resolve_folder, unique_path


class Detector(threading.Thread):
    """Runs detection 10 times per second and manages alerts."""
    HZ = 10

    def __init__(self, engine):
        super().__init__(daemon=True, name="detector")
        self.engine = engine
        self.lock = threading.RLock()
        self.active = False
        self.acked = None
        self.drone = DRONE_TYPES[1]
        self.started = self.ended = None
        self.env_at_clear = 0.0
        self.conf = 0.03
        self.threshold = 0.5
        self.history = deque(maxlen=120 * self.HZ)
        self.events = deque(maxlen=50)
        self.event = None
        self.counter = 0
        self.ev_ver = 0
        self.writers = {}
        engine.listeners.append(self.feed)
        engine.drone_source = self.sim_drone


    def run(self):
        """Detection loop."""
        while True:
            try:
                self.step()
            except Exception as e:
                report("Detector error: {}".format(e))
            time.sleep(1.0 / self.HZ)

    def step(self):
        """One detection tick (simulated); the model will be called here."""
        now = time.time()
        with self.lock:
            if self.active:
                target = 0.62 + 0.34 * min(1.0, (now - self.started) / 2.5)
                noise = 0.02
            else:
                target, noise = 0.035, 0.01
            self.conf += (target - self.conf) * 0.25 + random.gauss(0, noise)
            self.conf = min(0.995, max(0.005, self.conf))
            self.history.append((round(now, 2), round(self.conf, 3)))
            if self.event is not None:
                self.event["peak"] = max(self.event["peak"], self.conf)
            if self.writers and now - self.started > EVIDENCE_MAX_SEC:
                self.close_writers()

    def sim_drone(self):
        """Return loudness and sound profile of the simulated drone."""
        now = time.time()
        with self.lock:
            if self.active:
                lvl = min(1.0, (now - self.started) / 4.0) ** 1.5
            elif self.ended:
                lvl = self.env_at_clear * max(0.0, 1 - (now - self.ended) / 3.0)
            else:
                lvl = 0.0
            return lvl, self.drone["f0"], self.drone["nh"]


    def trigger(self, drone_id=None):
        """Raise a drone alert."""
        with self.lock:
            d = next((x for x in DRONE_TYPES if x["id"] == drone_id), self.drone)
            self.drone = d
            if self.active:
                self.event.update(drone=d["id"], drone_name=d["name"], cls=d["cls"])
                self.ev_ver += 1
                return
            now = time.time()
            self.active, self.acked, self.started, self.ended = True, None, now, None
            self.counter += 1
            self.event = {"id": self.counter, "start": now, "end": None, "drone": d["id"],
                          "drone_name": d["name"], "cls": d["cls"], "peak": self.conf,
                          "ack": None, "files": [], "folder": DETECTIONS_FOLDER}
            self.events.appendleft(self.event)
            self._open_writers()
            self.ev_ver += 1

    def clear(self):
        """Clear the alert."""
        with self.lock:
            if not self.active:
                return
            self.env_at_clear = self.sim_drone()[0]
            now = time.time()
            self.active, self.ended = False, now
            self.event["end"] = now
            self.close_writers()
            self._log_event(self.event)
            self.event = None
            self.ev_ver += 1

    def ack(self):
        """Acknowledge the alert."""
        with self.lock:
            if self.active and not self.acked:
                self.acked = time.time()
                self.event["ack"] = self.acked
                self.ev_ver += 1


    def _open_writers(self):
        """Start saving alert audio, including the last seconds before it."""
        folder = resolve_folder(DETECTIONS_FOLDER)
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            report("Alert audio NOT saved: cannot create {} ({})".format(folder, e))
            return
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        for m in self.engine.mic_list():
            if not m["online"]:
                continue
            name = "{}_alert{:03d}_{}_{}.wav".format(stamp, self.event["id"],
                                                    clean_name(self.drone["name"], "drone"), m["name"])
            path = unique_path(os.path.join(folder, name))
            try:
                wf = wave.open(path, "wb")
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self.engine.rate)
                for chunk in self.engine.ring_snapshot(m["name"]):
                    wf.writeframes(chunk)
            except OSError as e:
                report("Alert audio for {} NOT saved: {}".format(m["name"], e))
                continue
            self.writers[m["name"]] = wf
            self.event["files"].append(os.path.basename(path))

    def feed(self, mic, data):
        """Write incoming audio into the alert files."""
        with self.lock:
            wf = self.writers.get(mic)
            if wf is not None:
                try:
                    wf.writeframes(data)
                except OSError as e:
                    self.writers.pop(mic, None)
                    report("Alert audio for {} stopped (disk full?): {}".format(mic, e))

    def close_writers(self):
        """Finish the alert audio files."""
        with self.lock:
            for wf in self.writers.values():
                try:
                    wf.close()
                except Exception as e:
                    report("Could not finish an alert WAV: {}".format(e))
            self.writers = {}
            self.ev_ver += 1

    def _log_event(self, ev):
        """Append an alert to alerts_log.csv."""
        path = os.path.join(resolve_folder(DETECTIONS_FOLDER), "alerts_log.csv")
        new = not os.path.exists(path)
        fmt = lambda t: now_iso(t) if t else ""
        try:
            with open(path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["alert_id", "start", "end", "duration_s", "drone", "class",
                                "peak_confidence", "acknowledged", "source", "files"])
                w.writerow([ev["id"], fmt(ev["start"]), fmt(ev["end"]),
                            round((ev["end"] or time.time()) - ev["start"], 1), ev["drone_name"],
                            ev["cls"], round(ev["peak"], 3), fmt(ev["ack"]),
                            "simulated (operator)", " ".join(ev["files"])])
        except OSError as e:
            report("Could not write alerts_log.csv: {}".format(e))


    def brief(self):
        """Return the detection state for the pages."""
        with self.lock:
            return {"active": self.active, "ack": bool(self.acked), "started": self.started,
                    "id": self.event["id"] if self.event else None,
                    "drone": self.drone["id"], "drone_name": self.drone["name"],
                    "cls": self.drone["cls"], "conf": round(self.conf, 3),
                    "thr": self.threshold, "ev": self.ev_ver, "rec_evidence": bool(self.writers)}

    def event_list(self):
        """Return the alert history."""
        with self.lock:
            return [dict(e, files=list(e["files"])) for e in self.events]

    def history_list(self, seconds=90):
        """Return recent confidence values."""
        cut = time.time() - seconds
        with self.lock:
            return [h for h in self.history if h[0] >= cut]
