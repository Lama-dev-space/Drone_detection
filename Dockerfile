# Public demo image (Render or any Docker host). The host's PORT variable wins over ADD_PORT.
# Runs the app in DEMO mode: simulated microphones, limited recording, no deleting.
FROM python:3.11-slim

RUN pip install --no-cache-dir flask numpy

# Hugging Face Spaces runs containers as user 1000
RUN useradd -m -u 1000 user
USER user
WORKDIR /home/user/app
COPY --chown=user *.py ./
COPY --chown=user templates ./templates
COPY --chown=user static ./static

ENV ADD_DEMO=1 \
    ADD_PORT=7860 \
    PYTHONUNBUFFERED=1
EXPOSE 7860
CMD ["python", "-u", "app.py"]
