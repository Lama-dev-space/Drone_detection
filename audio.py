"""Live audio capture from the microphones (or simulated audio)."""

import math
import re
import time
import array
import random
import threading
import subprocess
from collections import deque, OrderedDict

from config import SIMULATION, MICROPHONES, CHUNK_SEC, PREROLL_SEC
from common import log, report, pcm_stats, to_db


_mic_cache = {"t": 0, "data": None}
_mic_lock = threading.Lock()


def detect_mics(force=False):
    """Find the configured mics by name in arecord -l."""
    with _mic_lock:
        if not force and _mic_cache["data"] and time.time() - _mic_cache["t"] < 5:
            return _mic_cache["data"]

        cards = []
        if not SIMULATION:
            try:
                p = subprocess.run(["arecord", "-l"], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, universal_newlines=True, timeout=5)
                for m in re.finditer(r"card (\d+): (\S+) \[(.*?)\], device (\d+): (.*)", p.stdout):
                    cards.append({"card": m.group(1), "id": m.group(2),
                                  "desc": m.group(3) + " " + m.group(5), "dev": m.group(4)})
                if p.returncode != 0:
                    report("'arecord -l' failed: " + (p.stderr.strip() or "exit code {}".format(p.returncode)))
            except Exception as e:
                report("Cannot run 'arecord -l': {}".format(e))

        result, used = [], set()
        for mic in MICROPHONES:
            entry = {"name": mic["name"], "device": "", "detected": False, "desc": "",
                     "match": mic["match"]}
            if SIMULATION:
                entry.update(detected=True, desc="simulated", device="sim")
            else:
                for c in cards:
                    key = (c["card"], c["dev"])
                    if key not in used and mic["match"].lower() in (c["id"] + " " + c["desc"]).lower():
                        used.add(key)
                        entry.update(detected=True, desc=c["desc"].strip(),
                                     device="plughw:{},{}".format(c["card"], c["dev"]))
                        break
            result.append(entry)

        _mic_cache.update(t=time.time(), data=result)
        return result


class AudioEngine:
    """Continuous capture of all mics, shared by recorder, detector and pages."""
    def __init__(self):
        self.cond = threading.Condition()
        self.rate = 48000
        self.workers = []
        self.seq = 0
        self.feed = deque(maxlen=400)
        self.listeners = []
        self.drone_source = lambda: (0.0, 200, 6)
        self.started = time.time()
        self._reset()

    def _reset(self):
        """Clear mic status and audio buffers."""
        self.mics = OrderedDict((m["name"], {"name": m["name"], "device": "", "desc": "", "error": "",
                                             "rms": -120.0, "peak": -120.0, "last": 0.0})
                                for m in MICROPHONES)
        self.ring = {m["name"]: deque(maxlen=int(PREROLL_SEC / CHUNK_SEC)) for m in MICROPHONES}

    def start(self, rate):
        """Start capturing all mics at the given sample rate."""
        self.stop()
        with self.cond:
            self.rate = int(rate)
            self._reset()
            self.feed.clear()
        if SIMULATION:
            self.workers = [SimSource(self, [m["name"] for m in MICROPHONES], self.rate)]
        else:
            self.workers = [MicStream(self, m, self.rate) for m in MICROPHONES]
        for w in self.workers:
            w.start()

    def stop(self):
        """Stop all capture threads."""
        for w in self.workers:
            w.stop()
        for w in self.workers:
            w.join(timeout=3)
        self.workers = []

    def set_status(self, name, **kw):
        """Update the status of one mic."""
        with self.cond:
            if name in self.mics:
                self.mics[name].update(kw)

    def on_chunk(self, name, data):
        """Handle a new piece of audio from one mic."""
        ss, pk, n = pcm_stats(data)
        with self.cond:
            self.seq += 1
            self.feed.append((self.seq, name, data))
            self.ring[name].append(data)
            m = self.mics[name]
            m.update(rms=to_db(math.sqrt(ss / n)) if n else -120.0, peak=to_db(pk),
                     last=time.time(), error="")
            self.cond.notify_all()
        for fn in self.listeners:
            try:
                fn(name, data)
            except Exception as e:
                report("Audio processing error: {}".format(e))

    def wait_new(self, after, timeout=1.0):
        """Wait for audio newer than `after` and return it."""
        with self.cond:
            if self.seq <= after:
                self.cond.wait(timeout)
            if self.seq <= after:
                return self.seq, []
            return self.seq, [x for x in self.feed if x[0] > after]

    def ring_snapshot(self, name):
        """Return the last seconds of audio of one mic."""
        with self.cond:
            return list(self.ring.get(name, []))

    def mic_list(self):
        """Return the status of every mic."""
        now = time.time()
        with self.cond:
            out = []
            for m in self.mics.values():
                d = dict(m)
                d["online"] = now - m["last"] < 1.5
                if not d["online"]:
                    d["rms"] = d["peak"] = -120.0
                out.append(d)
            return out

    def levels(self):
        """Return {mic: [rms dB, peak dB, online]}."""
        return {m["name"]: [m["rms"], m["peak"], m["online"]] for m in self.mic_list()}


class MicStream(threading.Thread):
    """Streams one microphone with arecord and restarts it if it stops."""

    def __init__(self, engine, mic, rate):
        super().__init__(daemon=True, name="mic-" + mic["name"])
        self.engine, self.mic, self.rate = engine, mic, rate
        self._stop_ev = threading.Event()
        self.proc = None
        self.err_lines = deque(maxlen=5)
        self.missing = False

    def stop(self):
        """Stop the stream."""
        self._stop_ev.set()
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except OSError as e:
                log("{}: could not stop arecord: {}".format(self.mic["name"], e))

    def _drain(self, pipe):
        """Read arecord error messages."""
        for line in iter(pipe.readline, b""):
            self.err_lines.append(line.decode("utf-8", "ignore").strip())

    def run(self):
        """Find the mic, run arecord and pass the audio on."""
        name = self.mic["name"]
        nbytes = int(self.rate * CHUNK_SEC) * 2
        while not self._stop_ev.is_set():
            info = next((m for m in detect_mics(force=True) if m["name"] == name), None)
            if not info or not info["detected"]:
                msg = "not connected (no '{}' in arecord -l)".format(self.mic["match"])
                if not self.missing:
                    log("{}: {}".format(name, msg))
                    self.missing = True
                self.engine.set_status(name, device="", desc="", error=msg)
                self._stop_ev.wait(3)
                continue
            self.missing = False
            dev = info["device"]
            cmd = ["arecord", "-q", "-D", dev, "-f", "S16_LE", "-r", str(self.rate),
                   "-c", "1", "-t", "raw"]
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            except OSError as e:
                self.engine.set_status(name, error="Cannot start arecord: {}".format(e))
                report("{}: cannot start arecord: {}".format(name, e))
                self._stop_ev.wait(3)
                continue
            self.err_lines.clear()
            threading.Thread(target=self._drain, args=(self.proc.stderr,), daemon=True).start()
            self.engine.set_status(name, device=dev, desc=info["desc"], error="")
            log("{}: recording from {} ({}) at {} Hz".format(name, dev, info["desc"], self.rate))
            out = self.proc.stdout
            while not self._stop_ev.is_set():
                data = out.read(nbytes)
                if not data or len(data) < 2:
                    break
                self.engine.on_chunk(name, data[: len(data) // 2 * 2])
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            if not self._stop_ev.is_set():
                time.sleep(0.2)
                last = self.err_lines[-1] if self.err_lines else "audio stream ended"
                self.engine.set_status(name, error="arecord stopped: " + last)
                report("{} ({}): arecord stopped: {} - restarting in 3 s".format(name, dev, last))
                self._stop_ev.wait(3)


class SimSource(threading.Thread):
    """Synthetic audio for all mics: noise plus drone sound during alerts."""

    def __init__(self, engine, names, rate):
        super().__init__(daemon=True, name="sim-audio")
        self.engine, self.names, self.rate = engine, names, rate
        self._stop_ev = threading.Event()
        self.rnd = random.Random(7)
        self.ph = [0.0] * 16
        self.t = 0.0
        self.lp = [(0.0, 0.0)] * len(names)
        self.gains = [1.0, 0.72, 0.85, 0.6][: len(names)] + [0.8] * max(0, len(names) - 4)

    def stop(self):
        """Stop the simulation."""
        self._stop_ev.set()

    def run(self):
        """Produce simulated audio in real time."""
        n = int(self.rate * CHUNK_SEC)
        for name in self.names:
            self.engine.set_status(name, device="sim", desc="simulated")
        next_t = time.time()
        while not self._stop_ev.is_set():
            chunks = self._synth(n)
            for name, data in zip(self.names, chunks):
                self.engine.on_chunk(name, data)
            next_t += CHUNK_SEC
            delay = next_t - time.time()
            if delay > 0:
                self._stop_ev.wait(delay)
            elif delay < -1:
                next_t = time.time()

    def _synth(self, n):
        """Generate n samples for every mic."""
        lvl, f0, nh = self.engine.drone_source()
        dt = 1.0 / self.rate
        two_pi, sin = 2 * math.pi, math.sin
        self.t += n * dt
        drone = None
        if lvl > 0.002:
            f = f0 * (1 + 0.025 * sin(two_pi * 0.21 * self.t) + 0.008 * sin(two_pi * 1.9 * self.t))
            drone = [0.0] * n
            for k in range(min(nh, len(self.ph))):
                fk = f * (k + 1)
                if fk > self.rate * 0.45:
                    break
                w = 0.11 * lvl / (k + 1) ** 0.75
                inc = two_pi * fk * dt
                p = self.ph[k]
                drone = [d + w * sin(p + inc * i) for i, d in enumerate(drone)]
                self.ph[k] = (p + inc * n) % two_pi
        gust = 1.0 + 0.6 * max(0.0, sin(two_pi * 0.05 * self.t)) ** 3
        rnd = self.rnd.random
        out = []
        for m in range(len(self.names)):
            (lp, lp2), g = self.lp[m], self.gains[m]
            buf = array.array("h", bytes(2 * n))
            buzz = 0.03 * lvl * g
            for i in range(n):
                w = rnd() - 0.5
                lp += 0.04 * (w - lp)
                lp2 += 0.04 * (lp - lp2)
                v = 3.0 * gust * lp2 + 0.0012 * w
                if drone is not None:
                    v += g * drone[i] + buzz * (rnd() - 0.5)
                s = int(v * 32767)
                buf[i] = 32767 if s > 32767 else (-32768 if s < -32768 else s)
            self.lp[m] = (lp, lp2)
            out.append(buf.tobytes())
        return out
