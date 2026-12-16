# Acoustic Drone Detection – Recorder + Monitor

Two web interfaces served by one Flask app (`app.py`):

| Page | URL | Purpose |
|---|---|---|
| **Monitor** | `http://<ip>:5000/monitor` | Live listening: spectrogram, waveform, sensor levels, detection confidence, alerts, event log with evidence audio |
| **Recorder** | `http://<ip>:5000/recorder` | Dataset collection: labelled drone / background clips + metadata CSV |

Both pages share one continuous capture of every microphone, so you can record a
dataset while the monitor is open.

## Files

| File | Contents |
|---|---|
| `app.py` | Web pages + API routes, start-up. **Start this file** (`bash run.sh` or `python3 app.py`) |
| `config.py` | Microphones (`MICROPHONES`), drone types, folders, form lists |
| `common.py` | Problem reporting (red bar), helpers, `settings.json`, audio levels |
| `audio.py` | Mic detection by name, live capture with `arecord`, simulated audio |
| `recorder.py` | Dataset clips + `recordings_log.csv` |
| `detector.py` | Alerts, alert audio + `alerts_log.csv` (simulated for now) |
| `model.py` | **The model**: `load()` + `predict()` - not connected yet |
| `templates/`, `static/` | The two web pages, shared top bar, theme and live-audio code |
| `setup.sh`, `run.sh` | One-time setup / start (Pi and DGX) |

Keep all `.py` files together in the same folder - `app.py` imports the others.

## Run it (Raspberry Pi or NVIDIA DGX Spark - same files, same steps)

1. Copy the whole `drone_detection_app` folder to the machine (USB stick or `scp -r`).
2. Plug in both microphones.
3. In a terminal, inside the folder:

```bash
sed -i 's/$//' *.sh     # only needed if the .sh files were edited on Windows
bash setup.sh             # once: installs packages, shows versions, mics and clock
bash run.sh               # every time (or: bash run.sh --port 8080)
```

4. The terminal prints the address, e.g. `http://192.168.1.42:5000/monitor`.
   Open it from a laptop on the same network (recommended, especially on a Pi 3).

Optional: `ADD_NODE_NAME="Roof Pi" bash run.sh` sets the name in the top bar
(default: the machine's hostname). `ADD_SIMULATION=1 bash run.sh` = demo without mics.

### Two screens (Monitor on one, Recorder on the other)

Both pages read the same live audio from the server, so they work at the same time.
Open one page, then press the **two-windows button** at the right of the top bar: it opens
the other page in its own window (newer Chrome asks once to "manage windows" and then places
it on the other screen; otherwise drag it there).

* Recording clips while the Monitor runs is fine - nothing is interrupted.
* While the Monitor has an alert, the Recorder shows a red **DRONE ALERT** chip, and the
  Monitor shows **REC 3/10** while the Recorder records.
* Changing the **sample rate** restarts the mics, so it is refused while an alert is active.
* Click once anywhere on the Monitor window after opening it - browsers only allow the alarm
  sound after a click in that window.
* Keyboard shortcuts (D, C, A ...) work in the window you clicked last.

### Before you run - checklist (problems seen with the older recorder)

| Problem | What this app does | What you check |
|---|---|---|
| Old Python / Flask / Chromium on the Pi | Written for Python 3.5+, Flask 0.12+, old Chromium (no `max_age`, no `capture_output`, no `??`, no `AbortController`, no CSS `inset`) | `setup.sh` prints the versions - Python must be 3.5 or newer |
| Errors hidden in `try/except: pass` | Every error is printed in the terminal **and** shown in a red PROBLEM bar on both pages | Look at the red bar / terminal |
| USB card numbers change | Mics are found **by name** (`samson`, `umik` in `arecord -l`). A missing mic shows **NOT FOUND** - no guessing | `setup.sh` says `OK SAMSON found` / `OK UMIK-1 found` |
| Wrong clock (Pi 3 has no clock battery) | Top-bar clock shows the **Pi's** time; turns amber "CHECK CLOCK" if it differs from your laptop by > 2 min | Connect to internet, or `sudo date -s "2026-12-15 10:30:00"` |
| Windows line endings | All files are saved with LF | If `$'': command not found`: `sed -i 's/$//' *.sh` |
| Emoji as boxes | Only plain symbols (● ■ ▶ ✕) | - |
| Pi 3 is slow | The Pi only records and streams; spectrograms are drawn by the viewing browser | Open the pages from a laptop, keep 1-2 tabs open |
| `pip install` fails / slow | `setup.sh` uses `apt-get` only | - |

### Differences Pi vs DGX

* **Raspberry Pi 3**: fine for recording + simulated alerts. Avoid opening the Monitor
  in Chromium on the Pi itself. Flex-box spacing can look slightly tighter in very old
  Chromium - only cosmetic. A future model must be small (TFLite / ONNX).
* **DGX Spark**: everything is fast; the real model can run on the GPU. If the page
  doesn't open from a laptop: `sudo ufw allow 5000/tcp`.

## Demo: simulated alerts (no model yet)

On the Monitor page:

| Key | Action |
|---|---|
| `D` / `Space` | raise a drone alert |
| `C` / `Esc` | clear the alert |
| `A` | acknowledge (stops the alarm sound) |
| `M` | alarm sound on / off |
| `1`–`6` | choose which drone type the alert shows |
| `H` | hide / show the demo panel (so the audience doesn't see it) |
| `F` | full screen |

Alerts can also be raised from another device:

```bash
curl -X POST http://<ip>:5000/api/alert -H "Content-Type: application/json" -d '{"action":"trigger","drone":"mavic3"}'
curl -X POST http://<ip>:5000/api/alert -H "Content-Type: application/json" -d '{"action":"clear"}'
```

Every alert saves the audio of each mic (5 s before the alert until it is
cleared) to `detections/`, and a row in `detections/alerts_log.csv`.

In simulation mode a drone-like harmonic sound is mixed into the audio while an
alert is active (and while recording a "Drone" clip), so the spectrogram reacts.
With real microphones only the alert UI is simulated – the audio is real.

## Plugging in the model later

The model goes in `model.py` (`load()` once at start-up, `predict(model, audio, rate)`
returning 0..1). `Detector.step()` in `detector.py` runs 10×/s: replace the simulated
confidence there with `model.predict(...)` (the last seconds of audio are available from
`engine.ring_snapshot(mic_name)`), and call `self.trigger()` / `self.clear()` when the
confidence crosses `self.threshold`. The UI needs no change.

## Recording settings (Recorder page)

| Setting | Meaning |
|---|---|
| Class label | **Drone present** or **Background (no drone)** - the label of every clip |
| Drone model, flight pattern | Which drone and what it is doing (Drone clips only) |
| Distance to mic, altitude | Metres from the mic / above ground (Drone clips only) |
| Background source | What is heard instead of a drone (Background clips only) |
| Environment, wind | Where you record and how windy it is |
| Session ID, notes | Your own reference, e.g. `S01`; saved in the CSV |
| Microphones | Tick the mics to record from; each ticked mic gives its own WAV per clip. A mic that is not connected must be unticked |
| Clip length (s) | Length of every WAV file |
| Session length | Total time; number of clips = session length / clip length |
| Sample rate | 48 kHz is recommended; changing it restarts the mics |
| Save to folder | Relative to the app folder (default `dataset`) |

**Start session** records clips back to back for the session length (Pause / Resume /
Stop). **Single clip** records one clip. Stop deletes only the clip that is unfinished.

Using one mic: untick the other one. If a mic stops sending audio during a session,
the recording continues with the remaining mics and the page says so. To remove a mic
completely, delete its line from `MICROPHONES` in `config.py`.

## Dataset output

Clips go to the chosen folder (default `dataset/`):

```
20261213_drone_DJI-Mini-4-Pro_Hover_20m_UMIK1_143012.wav
20261213_background_Road-traffic_SAMSON_143512.wav
```

and every clip gets a row in `recordings_log.csv` with: session id, label,
drone model, flight pattern, distance, altitude, background source,
environment, wind, mic, device, sample rate, duration, RMS / peak level,
clipping flag and notes.
