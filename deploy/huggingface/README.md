---
title: Acoustic Drone Detection
emoji: 🛰️
colorFrom: blue
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
short_description: Live demo of an acoustic drone detection dashboard
---

# Acoustic Drone Detection – public demo

A Flask dashboard for detecting drones by sound. It has two pages:

* **Monitor**: live spectrogram, waveform, mic levels, detection confidence, alarm and event log.
* **Recorder**: records labelled drone and background clips to build a training dataset.

This demo runs with **simulated microphones**. On the Monitor, click **Raise alert** to see
the alarm. On the Recorder, record short clips and open them to inspect their spectrograms.
