# Put the public demo online (Render, free plan)

The demo runs the same app with `ADD_DEMO=1` (set in the `Dockerfile`):

* microphones are simulated (no hardware needed)
* recording is limited to 5 s clips and 30 s sessions, always into `dataset/`
* only the newest 40 clips / alert recordings are kept
* sample rate and folder can't be changed, settings aren't saved, deleting is turned off
* other folders on the server can't be listed or downloaded

## Try it on your own computer first

```bash
ADD_DEMO=1 python app.py          # then open http://localhost:5000/monitor
```

On Windows PowerShell: `$env:ADD_DEMO="1"; python app.py`

## Deploy

1. Sign up at https://render.com with **GitHub** (use the account that owns this repository).
2. **New +** → **Web Service** → connect GitHub and pick the `Drone_detection` repository.
   (If it isn't listed: **Configure account** and give Render access to it.)
3. Settings:
   * **Language / Runtime**: Docker (found automatically from the `Dockerfile`)
   * **Branch**: `main`
   * **Region**: the one closest to you
   * **Instance type**: **Free**
   * Leave the rest as it is. No environment variables are needed: Render sets `PORT`
     and the app listens on it.
4. **Deploy Web Service**. The first build takes a few minutes; watch the logs.
   When they show `Running on http://...`, the app is live.
5. The address is at the top of the page, e.g. `https://drone-detection-xxxx.onrender.com`.
   Use it as `demo.url` in the portfolio.

## Good to know

* Free services sleep after 15 minutes without visitors. The next visitor wakes them,
  which takes about a minute.
* Files are not kept: every restart or deploy starts with empty `dataset/` and `detections/`.
  That's fine for the demo.
* Every `git push` to `main` redeploys automatically.
