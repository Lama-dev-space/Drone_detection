#!/bin/bash
# One-time setup for Raspberry Pi and DGX Spark: bash setup.sh

cd "$(dirname "$0")" || exit 1

if [ "$(uname -s)" != "Linux" ]; then
  echo "setup.sh is for the Raspberry Pi / DGX Spark (Linux)."
  echo "On Windows nothing needs installing except Flask (pip install flask); start the app with:"
  echo "    python app.py"
  echo "(Windows has no arecord, so the app runs with simulated audio.)"
  exit 0
fi
sed -i 's/\r$//' ./*.sh 2>/dev/null

echo
echo "=== 1/5  Installing packages with apt ==="
sudo apt-get update
sudo apt-get install -y alsa-utils python3-flask python3-numpy || {
  echo "!! apt-get install failed - read the message above. The app needs python3-flask and alsa-utils."
  exit 1
}

echo
echo "=== 2/5  Allow this user to use the microphones ==="
if id -nG "$USER" | grep -qw audio; then
  echo "$USER is already in the 'audio' group."
else
  sudo usermod -aG audio "$USER"
  echo "Added $USER to the 'audio' group -> LOG OUT AND BACK IN (or reboot) once."
fi

echo
echo "=== 3/5  Software versions on this machine ==="
python3 --version
python3 - <<'EOF'
import sys
try:
    from importlib.metadata import version
    fv = version("flask")
except Exception:
    import flask
    fv = getattr(flask, "__version__", "?")
print("Flask", fv)
try:
    import numpy
    print("numpy", numpy.__version__)
except ImportError:
    print("numpy not installed (optional)")
if sys.version_info < (3, 5):
    print("!! Python is older than 3.5 - this app will NOT run. Update Raspberry Pi OS.")
EOF
if command -v chromium-browser >/dev/null; then chromium-browser --version
elif command -v chromium >/dev/null; then chromium --version
else echo "No Chromium here - open the pages from a laptop browser."; fi

echo
echo "=== 4/5  Microphones (found by NAME, card numbers do not matter) ==="
if arecord -l; then
  arecord -l | grep -qi samson && echo "OK  SAMSON found" || echo "!!  SAMSON NOT found - plug it in"
  arecord -l | grep -qi umik   && echo "OK  UMIK-1 found" || echo "!!  UMIK-1 NOT found - plug it in"
else
  echo "!! 'arecord -l' failed"
fi

echo
echo "=== 5/5  Clock (file names use it) ==="
echo "This machine says: $(date '+%Y-%m-%d %H:%M:%S')"
if command -v timedatectl >/dev/null; then
  timedatectl status 2>/dev/null | grep -i -E "synchronized|NTP" || true
fi
echo "If the date/time is wrong: connect to the internet, or set it, e.g."
echo "    sudo date -s \"2026-12-15 10:30:00\""

echo
echo "Setup finished. Start the app with:   bash run.sh"
