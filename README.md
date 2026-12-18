# Content Production Studio (CPS)

Local-first autonomous AI video production studio built for **₹0 additional operating spend** using Google Gemini, Google Flow, local FFmpeg, Faster Whisper, Kokoro ONNX / Windows SAPI5, Pillow, SQLite, and Streamlit.

## Quick Start (Windows)

```powershell
# 1. Activate environment
.\.venv\Scripts\Activate.ps1

# 2. Launch the Streamlit Dashboard
streamlit run app/dashboard.py
```

Or run headlessly via CLI:

```powershell
python app/cli.py --topic "The Boy Who Asked Death Its Greatest Secret — Nachiketa and the Katha Upanishad" --trailer --mode mock --audio local --approve-and-export
```

## Run Automated Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

## Architecture

- `app/` — Streamlit dashboard & CLI runner
- `core/` — Pydantic models, config loader, SQLite + JSON `StateStore`, `BudgetManager`, 15-stage `ProductionOrchestrator`
- `providers/` — Pluggable interfaces for Gemini Chat, Google Flow, Kokoro/SAPI5 local TTS, and Resumable Manual Handoff
- `production/` — FFmpeg timeline editor, Faster Whisper subtitles, Pillow thumbnail composer, 9:16 Shorts/Reels exporter, Objective FFprobe/FFmpeg QC inspector
- `publishing/` — Approved export bundler & YouTube Studio handoff guide
- `analytics/` — Manual & YouTube Studio CSV analytics import + learning summaries
- `channels/` — Independent YAML channel profiles (starting with `transcendent_minds.yaml`)
- `prompts/` — Structured prompt templates for Research, Creative Director, Verification, Growth Packaging, and Multimodal QC
- `projects/` — Per-episode output folders (`research/`, `script/`, `storyboard/`, `assets/`, `audio/`, `thumbnails/`, `shorts/`, `metadata/`, `quality_reports/`, `final_video.mp4`, `production_manifest.json`)
