"""Dataset recorder: labelled clips and recordings_log.csv."""

import os
import csv
import json
import math
import time
import wave
import datetime
import threading

from common import (log, report, pcm_stats, to_db, clean_name, fmt_num,
                    resolve_folder, unique_path)


LOG_FIELDS = ["file", "datetime", "session_id", "label", "drone_model", "flight_pattern",
              "distance_m", "altitude_m", "background", "environment", "wind", "mic",
              "device", "sample_rate", "duration_s", "rms_dbfs", "peak_dbfs", "clipped", "notes"]


class Recorder:
    """Cuts labelled dataset clips from the live stream."""
    def __init__(self, engine):
        self.engine = engine
        self.lock = threading.RLock()
        self.state = self._blank()
        self.settings = None
        self.writers, self.mic_clip, self.clip_meta = {}, {}, {}
        self.n_clips = self.clip_samples = 0
        engine.listeners.append(self.feed)

    @staticmethod
    def _blank():
        """Return an empty recorder state."""
        return {
            "status": "idle",
            "mode": None, "clip_index": 0, "total_clips": 0, "clip_duration": 0,
            "clip_started": None, "session_started": None, "session_finished": None,
            "paused_total": 0.0, "paused_at": None, "settings": None, "levels": {},
            "last_files": [], "errors": [], "message": "Ready",
        }


    def busy(self):
        """True while recording or paused."""
        return self.state["status"] in ("recording", "paused")

    def start(self, settings, n_clips, mode):
        """Start a session or a single clip."""
        with self.lock:
            if self.busy():
                return False, "A recording is already running"
            self.settings = settings
            self.n_clips = n_clips
            self.clip_samples = max(1, int(round(settings["clip_duration"] * self.engine.rate)))
            self.writers, self.clip_meta = {}, {}
            self.mic_clip = {m: 0 for m in settings["mics"]}
            self.state = self._blank()
            self.state.update(status="recording", mode=mode, total_clips=n_clips,
                              clip_duration=settings["clip_duration"],
                              session_started=time.time(), settings=settings,
                              message="Waiting for audio…")
        return True, "Recording started"

    def pause(self):
        """Pause the session."""
        with self.lock:
            if self.state["status"] != "recording" or self.state["mode"] != "session":
                return False, "Nothing to pause"
            self._discard_partial()
            self.state.update(status="paused", paused_at=time.time(), clip_started=None,
                              message="Paused – press Resume to continue")
        return True, "Paused"

    def resume(self):
        """Resume the session."""
        with self.lock:
            if self.state["status"] != "paused":
                return False, "Nothing to resume"
            self.state["paused_total"] += time.time() - (self.state["paused_at"] or time.time())
            self.state.update(status="recording", paused_at=None,
                              message="Recording clip {} of {}".format(self.state["clip_index"] + 1, self.n_clips))
        return True, "Resumed"

    def stop(self):
        """Stop the session."""
        with self.lock:
            if not self.busy():
                return False, "Nothing is recording"
            self._discard_partial()
            done = self.state["clip_index"]
            self.state.update(status="stopped", clip_started=None, session_finished=time.time(),
                              message="Stopped by user after {} of {} clips".format(done, self.n_clips))
        return True, "Stopped"

    def snapshot(self):
        """Return the full state for the Recorder page."""
        with self.lock:
            s = json.loads(json.dumps(self.state))
        s["server_time"] = time.time()
        s["busy"] = s["status"] in ("recording", "paused")
        return s

    def brief(self):
        """Return a short state for the live stream."""
        with self.lock:
            st = self.state
            return {"status": st["status"], "clip_index": st["clip_index"],
                    "total_clips": st["total_clips"],
                    "label": (st["settings"] or {}).get("label")}


    def feed(self, mic, data):
        """Write incoming audio into the current clips."""
        with self.lock:
            if self.state["status"] != "recording" or mic not in self.mic_clip:
                return
            self._drop_silent_mics()
            if self.state["status"] != "recording" or mic not in self.mic_clip:
                return
            try:
                while data:
                    k = self.mic_clip[mic]
                    if k >= self.n_clips:
                        return
                    w = self.writers.get(mic)
                    if w is None:
                        w = self.writers[mic] = self._open(mic, k)
                    need = (self.clip_samples - w["n"]) * 2
                    part, data = data[:need], data[need:]
                    w["wf"].writeframes(part)
                    ss, pk, n = pcm_stats(part)
                    w["n"] += n
                    w["ss"] += ss
                    w["pk"] = max(w["pk"], pk)
                    if w["n"] >= self.clip_samples:
                        self._close(mic, w, k)
                        del self.writers[mic]
                        self.mic_clip[mic] = k + 1
                        self._check_done(k)
                        if self.state["status"] != "recording":
                            return
            except OSError as e:
                self._error("Write failed: {}".format(e))
                self._discard_partial()
                self.state.update(status="error", clip_started=None, session_finished=time.time(),
                                  message="Stopped: cannot write to the folder ({})".format(e))


    def _drop_silent_mics(self):
        """Continue without mics that stopped sending audio."""
        now = time.time()
        if now - (self.state["session_started"] or now) < 3:
            return
        last = {m["name"]: m["last"] for m in self.engine.mic_list()}
        for mic in [m for m in self.mic_clip if now - last.get(m, 0) > 3]:
            w = self.writers.pop(mic, None)
            if w is not None:
                try:
                    w["wf"].close()
                    os.remove(w["path"])
                except OSError as e:
                    log("could not remove partial clip {}: {}".format(w["path"], e))
                for meta in self.clip_meta.values():
                    if w["path"] in meta["paths"]:
                        meta["paths"].remove(w["path"])
            del self.mic_clip[mic]
            msg = "{} stopped sending audio - recording continues without it".format(mic)
            self._error(msg)
            report(msg)
        if not self.mic_clip:
            self._discard_partial()
            self.state.update(status="error", clip_started=None, session_finished=time.time(),
                              message="Stopped: no microphone is sending audio")
            return
        for k in sorted(self.clip_meta):
            if self.state["status"] != "recording":
                break
            self._check_done(k)

    def _filename(self, mic, when):
        """Build the file name of a clip."""
        s = self.settings
        d, t = when.strftime("%Y%m%d"), when.strftime("%H%M%S")
        if s["label"] == "Drone":
            parts = [d, "drone", clean_name(s["drone"], ""), clean_name(s["pattern"], ""),
                     fmt_num(s["distance"]) + "m" if s["distance"] != "" else "", mic, t]
        else:
            parts = [d, "background", clean_name(s["background"], ""), mic, t]
        return "_".join(p for p in parts if p) + ".wav"

    def _open(self, mic, k):
        """Open a new WAV file for a clip."""
        meta = self.clip_meta.get(k)
        if meta is None:
            meta = self.clip_meta[k] = {"when": datetime.datetime.now(), "t": time.time(),
                                        "files": {}, "levels": {}, "rows": [], "paths": []}
            self.state.update(clip_started=meta["t"],
                              message="Recording clip {} of {}".format(k + 1, self.n_clips))
        folder = resolve_folder(self.settings["folder"])
        os.makedirs(folder, exist_ok=True)
        path = unique_path(os.path.join(folder, self._filename(mic, meta["when"])))
        wf = wave.open(path, "wb")
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(self.engine.rate)
        meta["paths"].append(path)
        return {"wf": wf, "path": path, "n": 0, "ss": 0.0, "pk": 0}

    def _close(self, mic, w, k):
        """Close a clip and prepare its log row."""
        w["wf"].close()
        meta = self.clip_meta[k]
        rms = math.sqrt(w["ss"] / w["n"]) if w["n"] else 0
        lv = {"rms_db": to_db(rms), "peak_db": to_db(w["pk"]), "clipped": w["pk"] >= 32766}
        name = os.path.basename(w["path"])
        meta["files"][mic] = name
        meta["levels"][mic] = lv
        if lv["rms_db"] < -75:
            self._error("{}: clip is almost silent ({} dBFS) – check the mic".format(mic, lv["rms_db"]))
        if lv["clipped"]:
            self._error("{}: clip is clipping – lower the gain".format(mic))
        s = self.settings
        drone = s["label"] == "Drone"
        dev = next((m["device"] for m in self.engine.mic_list() if m["name"] == mic), "")
        meta["rows"].append([
            name, meta["when"].strftime("%Y-%m-%dT%H:%M:%S"), s["session_id"], s["label"],
            s["drone"] if drone else "", s["pattern"] if drone else "",
            s["distance"] if drone else "", s["altitude"] if drone else "",
            "" if drone else s["background"], s["environment"], s["wind"], mic, dev,
            self.engine.rate, s["clip_duration"], lv["rms_db"], lv["peak_db"], lv["clipped"], s["notes"]])

    def _check_done(self, k):
        """Finish a clip once every mic has it."""
        if not all(c > k for c in self.mic_clip.values()):
            return
        meta = self.clip_meta.pop(k, None) or {}
        self._log(meta.get("rows", []))
        nxt = self.clip_meta.get(k + 1)
        self.state.update(clip_index=k + 1, levels=meta.get("levels", {}),
                          last_files=list(meta.get("files", {}).values()),
                          clip_started=nxt["t"] if nxt else None)
        if k + 1 >= self.n_clips:
            n = k + 1
            self.state.update(status="finished", clip_started=None, session_finished=time.time(),
                              message="Finished – {} clip{} recorded".format(n, "" if n == 1 else "s"))
        elif nxt is None:
            self.state["message"] = "Recording clip {} of {}".format(k + 2, self.n_clips)

    def _discard_partial(self):
        """Delete clips that are not complete."""
        for w in self.writers.values():
            try:
                w["wf"].close()
            except Exception as e:
                log("closing partial clip failed: {}".format(e))
        self.writers = {}
        for meta in self.clip_meta.values():
            for p in meta["paths"]:
                try:
                    os.remove(p)
                except OSError as e:
                    report("Could not delete unfinished clip {}: {}".format(os.path.basename(p), e))
        self.clip_meta = {}
        done = self.state["clip_index"]
        for m in self.mic_clip:
            self.mic_clip[m] = done

    def _error(self, msg):
        """Add a message to the error list of the page."""
        self.state["errors"] = (self.state["errors"] + [
            "{}  {}".format(datetime.datetime.now().strftime("%H:%M:%S"), msg)])[-20:]

    def _log(self, rows):
        """Append rows to recordings_log.csv."""
        if not rows:
            return
        log = os.path.join(resolve_folder(self.settings["folder"]), "recordings_log.csv")
        new = not os.path.exists(log)
        try:
            with open(log, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(LOG_FIELDS)
                w.writerows(rows)
        except OSError as e:
            self._error("Could not write metadata log: {}".format(e))
            report("Could not write recordings_log.csv: {}".format(e))
