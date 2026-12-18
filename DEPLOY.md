# Put the public demo online (Hugging Face Spaces, free)

The demo runs the same app with `ADD_DEMO=1`:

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

1. Sign in at https://huggingface.co and go to **New Space**.
2. Name it (for example `drone-detection-demo`), choose **Docker** → **Blank**, visibility **Public**, then **Create Space**.
3. In the Space, open **Files** → **Add file** → **Upload files** and upload:
   * `Dockerfile`
   * all `.py` files
   * the `templates` and `static` folders
   * `deploy/huggingface/README.md`, uploaded as the Space's `README.md` (replace the one the Space created). Its header tells Hugging Face to use Docker on port 7860.
4. Hugging Face builds the image (a few minutes; watch **Logs**). When it says *Running*, the app is live.
5. The address to embed is `https://<your-username>-<space-name>.hf.space`
   (also under **⋮** → **Embed this Space**). Use it as `demoUrl` in the portfolio.

A free Space sleeps after about 48 hours without visitors. The next visitor wakes it up,
which takes about a minute.

## Updating

Upload the changed files again. The Space rebuilds by itself.
