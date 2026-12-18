# Troubleshooting & Browser Setup Guide

## 1. Enabling Chrome Remote Debugging for Automated Browser Steps

When Antigravity (or standalone Playwright CDP mode) connects to your active Chrome session:
1. Open `chrome://inspect/#remote-debugging` in Chrome and enable remote debugging.
2. When Chrome shows the **"Allow remote debugging?"** dialog, click **Allow**.
3. If `http://127.0.0.1:9222/json/version` is not reachable, Content Production Studio automatically falls back to **Resumable Manual Handoff** mode without losing any progress.

## 2. Keeping `C:` Drive Space Free on Windows

All heavy caches and tools are configured to stay inside `F:\Content Production Studio\`:
- Virtual environment: `.venv/`
- FFmpeg & FFprobe: `tools/ffmpeg/bin/`
- Whisper & Kokoro models: `.cache/`

## 3. Quota Exhaustion & Pause/Resume

- If Google Flow or Gemini quota is reached, CPS pauses in `paused_quota` or `paused_handoff`.
- Every completed scene asset, audio file, research report, and script is preserved in `projects/<episode_slug>/` and SQLite (`projects/cps_studio.db`).
- Clicking **Resume / Run Pipeline** continues strictly from the first incomplete stage.
