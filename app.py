"""Acoustic Drone Detection web server. Start with: python3 app.py"""

print("Starting Acoustic Drone Detection ...", flush=True)  # first sign of life in hosting logs

from flask import (Flask, render_template, request, jsonify, send_from_directory,
                   abort, Response, redirect)
import os
import csv
import sys
import json
import time
import base64
import socket
import datetime

from config import (DEMO, DEMO_MAX_CLIP_SEC, DEMO_MAX_SESSION_SEC, DEMO_KEEP_FILES,
                    DETECTIONS_FOLDER, SIMULATION, NODE_NAME, MICROPHONES, DRONE_TYPES, FLIGHT_PATTERNS,
                    BACKGROUNDS, ENVIRONMENTS, WIND_LEVELS, SAMPLE_RATES)
from common import (np, log, report, last_problem, problem_list, now_iso, safe_int,
                    safe_float, short_text, resolve_folder, load_settings, save_settings,
                    wav_info, prune_wavs)
from audio import AudioEngine, detect_mics
from recorder import Recorder
from detector import Detector

app = Flask(__name__)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0


engine = AudioEngine()
recorder = Recorder(engine)
detector = Detector(engine)


def _sim_sound():
    """Simulation only: add a drone sound while recording a Drone clip."""
    lvl, f0, nh = detector.sim_drone()
    st = recorder.state
    if st["status"] == "recording" and (st["settings"] or {}).get("label") == "Drone":
        name = st["settings"]["drone"].lower()
        d = next((x for x in DRONE_TYPES if x["name"].lower() in name or name in x["name"].lower()), DRONE_TYPES[1])
        dist = max(1.0, float(st["settings"].get("distance") or 20))
        return max(lvl, min(1.0, 15.0 / dist)), d["f0"], d["nh"]
    return lvl, f0, nh


engine.drone_source = _sim_sound


def demo_folder(folder):
    """Return the folder to use. In DEMO only 'dataset' and the detections folder are allowed."""
    if not DEMO:
        return resolve_folder(folder)
    path = resolve_folder(folder)
    allowed = [resolve_folder("dataset"), resolve_folder(DETECTIONS_FOLDER)]
    return path if path in allowed else allowed[0]


def page_ctx():
    """Values shared by both page templates."""
    return dict(simulation=SIMULATION, demo=DEMO, node_name=NODE_NAME,
                mic_names=[m["name"] for m in MICROPHONES], drones=DRONE_TYPES)


@app.route("/")
def home():
    """Redirect to the Monitor."""
    return redirect("/monitor")


@app.route("/monitor")
def monitor_page():
    """Monitor page."""
    return render_template("monitor.html", page="monitor", **page_ctx())


@app.route("/recorder")
def recorder_page():
    """Recorder page."""
    settings = load_settings()
    if DEMO:
        settings.update(folder="dataset", clip_duration=min(5, DEMO_MAX_CLIP_SEC),
                        session_value=20, session_unit="sec", sample_rate=engine.rate)
    return render_template("recorder.html", page="recorder", settings=settings,
                           demo_max_clip=DEMO_MAX_CLIP_SEC, demo_max_session=DEMO_MAX_SESSION_SEC,
                           sample_rates=SAMPLE_RATES, patterns=FLIGHT_PATTERNS,
                           backgrounds=BACKGROUNDS, environments=ENVIRONMENTS,
                           winds=WIND_LEVELS, **page_ctx())


@app.route("/api/stream")
def api_stream():
    """Live audio, levels and detection state (Server-Sent Events)."""
    names = [m["name"] for m in MICROPHONES]
    mic = request.args.get("mic")
    mic = mic if mic in names else names[0]
    want_pcm = request.args.get("pcm", "1") != "0"

    def gen():
        seq = engine.seq
        last = 0.0
        yield "retry: 1500\n\n"
        while True:
            seq, items = engine.wait_new(seq, 1.0)
            pcm = b"".join(d for _, m, d in items if m == mic) if want_pcm else b""
            now = time.time()
            if not pcm and now - last < (1.0 if want_pcm else 0.1):
                continue
            last = now
            payload = {"t": now, "rate": engine.rate, "mic": mic,
                       "clock": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                       "pcm": base64.b64encode(pcm).decode("ascii") if pcm else "",
                       "levels": engine.levels(), "det": detector.brief(),
                       "rec": recorder.brief(), "err": last_problem()}
            yield "data: " + json.dumps(payload) + "\n\n"

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/api/monitor")
def api_monitor():
    """Full state for the Monitor page."""
    return jsonify(simulation=SIMULATION, rate=engine.rate, node=NODE_NAME,
                   uptime=time.time() - engine.started, server_time=time.time(),
                   mics=engine.mic_list(), drones=DRONE_TYPES, det=detector.brief(),
                   history=detector.history_list(), events=detector.event_list(),
                   problems=problem_list())


@app.route("/api/alert", methods=["POST"])
def api_alert():
    """Raise, clear or acknowledge an alert."""
    d = request.get_json(force=True, silent=True) or {}
    action = d.get("action")
    if action == "trigger":
        if DEMO:
            prune_wavs(resolve_folder(DETECTIONS_FOLDER), DEMO_KEEP_FILES)
        detector.trigger(d.get("drone"))
    elif action == "clear":
        detector.clear()
    elif action == "ack":
        detector.ack()
    else:
        return jsonify(ok=False, message="action must be trigger, clear or ack"), 400
    return jsonify(ok=True, det=detector.brief())


@app.route("/api/status")
def api_status():
    """Recorder and mic status."""
    s = recorder.snapshot()
    det = {m["name"]: m for m in detect_mics()}
    mics = []
    for m in engine.mic_list():
        m["detected"] = det.get(m["name"], {}).get("detected", False)
        mics.append(m)
    s.update(mics=mics, simulation=SIMULATION, rate=engine.rate, problems=problem_list())
    return jsonify(s)


@app.route("/api/problems")
def api_problems():
    """List of reported problems."""
    return jsonify(problems=problem_list(), server_clock=now_iso())


def optional_number(value):
    """Return a number 0..100000, or "" when the field was left empty."""
    if value is None or str(value).strip() == "":
        return ""
    return safe_float(value, "", 0, 100000)


@app.route("/api/start", methods=["POST"])
def api_start():
    """Start recording."""
    d = request.get_json(force=True, silent=True) or {}
    mode = "single" if d.get("mode") == "single" else "session"

    clip = safe_float(d.get("clip_duration"), 5, 0.5, 3600)
    unit = "sec" if d.get("session_unit") == "sec" else "min"
    session_value = safe_float(d.get("session_value"), 0, 0)
    session_seconds = session_value * (60 if unit == "min" else 1)
    if DEMO:
        clip = min(clip, DEMO_MAX_CLIP_SEC)
        session_seconds = min(session_seconds, DEMO_MAX_SESSION_SEC)

    names = {x["name"] for x in MICROPHONES}
    mics = [m for m in (d.get("mics") or []) if m in names]
    if not mics:
        return jsonify(ok=False, message="Select at least one microphone"), 400
    offline = [m["name"] for m in engine.mic_list() if m["name"] in mics and not m["online"]]
    if offline:
        return jsonify(ok=False, message="{} not connected - untick it or plug it in".format(
            " and ".join(offline))), 409

    label = "Background" if str(d.get("label")).lower() == "background" else "Drone"
    settings = {
        "label": label,
        "drone": short_text(d.get("drone"), 60),
        "pattern": short_text(d.get("pattern"), 40),
        "distance": optional_number(d.get("distance")),
        "altitude": optional_number(d.get("altitude")),
        "background": short_text(d.get("background"), 60),
        "environment": short_text(d.get("environment"), 40),
        "wind": short_text(d.get("wind"), 20),
        "session_id": short_text(d.get("session_id"), 40),
        "notes": short_text(d.get("notes"), 300),
        "clip_duration": clip,
        "sample_rate": engine.rate if DEMO else safe_int(d.get("sample_rate"), 48000, 8000, 192000),
        "folder": "dataset" if DEMO else (d.get("folder") or "dataset").strip(),
        "mics": mics,
    }

    n_clips = 1 if mode == "single" else int(session_seconds // clip)
    if n_clips < 1:
        return jsonify(ok=False, message="Session is shorter than one clip"), 400
    if recorder.busy():
        return jsonify(ok=False, message="A recording is already running"), 409
    if settings["sample_rate"] != engine.rate and detector.brief()["active"]:
        return jsonify(ok=False, message="A drone alert is active on the Monitor. Clear it first, "
                       "or record at the current rate ({} Hz).".format(engine.rate)), 409

    if DEMO:
        prune_wavs(resolve_folder("dataset"), DEMO_KEEP_FILES)
    else:
        saved = load_settings()
        drones = [settings["drone"]] + [x for x in saved.get("drones", []) if x != settings["drone"]]
        saved.update(settings, session_value=session_value, session_unit=unit, drones=drones[:30])
        save_settings(saved)

    if settings["sample_rate"] != engine.rate:
        log("Sample rate changed {} -> {} Hz by the Recorder (Monitor follows automatically)".format(
            engine.rate, settings["sample_rate"]))
        detector.close_writers()
        engine.start(settings["sample_rate"])

    ok, msg = recorder.start(settings, n_clips, mode)
    return jsonify(ok=ok, message=msg), (200 if ok else 409)


@app.route("/api/pause", methods=["POST"])
def api_pause():
    """Pause recording."""
    ok, msg = recorder.pause()
    return jsonify(ok=ok, message=msg)


@app.route("/api/resume", methods=["POST"])
def api_resume():
    """Resume recording."""
    ok, msg = recorder.resume()
    return jsonify(ok=ok, message=msg)


@app.route("/api/stop", methods=["POST"])
def api_stop():
    """Stop recording."""
    ok, msg = recorder.stop()
    return jsonify(ok=ok, message=msg)


def read_meta(folder):
    """Read recordings_log.csv as {file: row}."""
    out = {}
    try:
        with open(os.path.join(folder, "recordings_log.csv"), newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                out[row.get("file")] = row
    except (OSError, csv.Error) as e:
        if os.path.exists(os.path.join(folder, "recordings_log.csv")):
            report("Could not read recordings_log.csv: {}".format(e))
    return out


@app.route("/api/recordings")
def api_recordings():
    """List the recorded clips of a folder."""
    folder = demo_folder(request.args.get("folder"))
    limit = safe_int(request.args.get("limit"), 300, 1, 5000)
    if not os.path.isdir(folder):
        return jsonify(folder=folder, files=[], total=0)
    entries = []
    for e in os.scandir(folder):
        if e.is_file() and e.name.lower().endswith(".wav"):
            st = e.stat()
            entries.append((st.st_mtime, e.name, st.st_size))
    entries.sort(reverse=True)
    meta = read_meta(folder)
    mic_names = [m["name"] for m in MICROPHONES]
    files = []
    for mtime, name, size in entries[:limit]:
        sr, dur = wav_info(os.path.join(folder, name))
        parts = name[:-4].split("_")
        row = meta.get(name, {})
        label = row.get("label") or ("Drone" if "drone" in parts else "Background" if "background" in parts else "")
        files.append({
            "name": name, "size": size, "mtime": mtime, "sample_rate": sr, "duration": dur,
            "mic": row.get("mic") or next((m for m in mic_names if m in parts), ""),
            "label": label,
            "drone": row.get("drone_model", ""), "pattern": row.get("flight_pattern", ""),
            "distance": row.get("distance_m", ""), "background": row.get("background", ""),
            "session_id": row.get("session_id", ""),
        })
    return jsonify(folder=folder, files=files, total=len(entries))


def _safe_file(folder_arg, name):
    """Check a requested WAV file name and return its folder."""
    folder = demo_folder(folder_arg)
    name = os.path.basename(name or "")
    if not name.lower().endswith(".wav") or not os.path.isfile(os.path.join(folder, name)):
        abort(404)
    return folder, name


@app.route("/api/file")
def api_file():
    """Send a WAV file."""
    folder, name = _safe_file(request.args.get("folder"), request.args.get("name"))
    resp = send_from_directory(folder, name, mimetype="audio/wav", conditional=True)
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/api/delete", methods=["POST"])
def api_delete():
    """Delete a WAV file."""
    if DEMO:
        return jsonify(ok=False, message="Deleting is turned off in the public demo"), 403
    d = request.get_json(force=True, silent=True) or {}
    folder, name = _safe_file(d.get("folder"), d.get("name"))
    try:
        os.remove(os.path.join(folder, name))
    except OSError as e:
        report("Could not delete {}: {}".format(name, e))
        return jsonify(ok=False, message="Could not delete: {}".format(e)), 500
    return jsonify(ok=True)


@app.errorhandler(500)
def server_error(e):
    """Report unexpected server errors."""
    report("Server error on {}: {}".format(request.path, getattr(e, "original_exception", e)))
    return jsonify(ok=False, message="Server error - see the red banner / terminal"), 500


def flask_version():
    """Return the installed Flask version."""
    try:
        from importlib.metadata import version
        return version("flask")
    except Exception:
        import flask
        return getattr(flask, "__version__", "?")


def local_ip():
    """Return this computer's IP address on the network."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "<this-computer-ip>"
    finally:
        s.close()


def startup_report():
    """Print versions, clock and microphones at start-up."""
    log("=" * 64)
    log("Acoustic Drone Detection on '{}'".format(NODE_NAME))
    log("Python {}   Flask {}   numpy {}".format(
        sys.version.split()[0], flask_version(), np.__version__ if np is not None else "not installed"))
    log("Clock of this computer: {}  <- file names use this. Wrong? Fix the time first!".format(
        datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    if DEMO:
        log("DEMO mode: simulated audio, recording limited to {} s clips / {} s sessions, "
            "deleting turned off".format(DEMO_MAX_CLIP_SEC, DEMO_MAX_SESSION_SEC))
    if SIMULATION:
        log("SIMULATION mode: synthetic audio (arecord not found or ADD_SIMULATION=1)")
    else:
        for m in detect_mics(force=True):
            log("  {:7s} -> {}".format(m["name"], "{} ({})".format(m["device"], m["desc"]) if m["detected"]
                                       else "NOT FOUND (looking for '{}' in arecord -l)".format(m["match"])))
    log("=" * 64)


if __name__ == "__main__":
    startup_report()
    engine.start(safe_int(load_settings().get("sample_rate"), 48000, 8000, 192000))
    detector.start()
    # PORT is set by hosting services such as Render; ADD_PORT is this app's own setting
    port = safe_int(os.environ.get("PORT") or os.environ.get("ADD_PORT"), 5000, 1, 65535)
    if "--port" in sys.argv[:-1]:
        port = safe_int(sys.argv[sys.argv.index("--port") + 1], port, 1, 65535)
    ip = local_ip()
    log("Open from any computer on the network:")
    log("  Monitor:  http://{}:{}/monitor".format(ip, port))
    log("  Recorder: http://{}:{}/recorder".format(ip, port))
    log("Web server listening on 0.0.0.0:{}".format(port))
    app.run(host="0.0.0.0", port=port, threaded=True)
