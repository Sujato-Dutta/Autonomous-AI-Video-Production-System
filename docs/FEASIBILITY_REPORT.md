# Phase 1 Feasibility Report (Verified 2026-12-15)

All findings below distinguish **directly observed** behavior from **pending / unverified** items to be completed in the next session.

## 1. Local Environment (Verified)
- **OS & Hardware**: Windows, AMD Ryzen 3 3200U (2 cores / 4 threads), ~9.94 GB RAM, `F:` drive (~590 GB free).
- **Python Environment**: `F:\Content Production Studio\.venv` (Python 3.12.10) with `streamlit`, `pydantic`, `pyyaml`, `pillow`, `faster-whisper`, `kokoro-onnx`, `soundfile`, `numpy`, `pytest`, `playwright`.
- **FFmpeg / FFprobe**: Version `9.1-essentials_build-www.gyan.dev` installed in `F:\Content Production Studio\tools\ffmpeg\bin\`.
- **Kokoro ONNX Local TTS**: Downloaded `kokoro-v1.0.onnx` and `voices-v1.0.bin` into `.cache/kokoro/`; synthesized `3.8s` WAV locally on CPU.
- **Faster Whisper**: Verified `base` (`cpu`, `int8`) via FFmpeg 16 kHz mono float32 PCM decoding into SRT subtitles.
- **Automated `pytest` Suite**: 7/7 tests passing (mock Gemini/Visuals + real local FFmpeg video assembly, Pillow 1280x720 thumbnails, 1080x1920 9:16 Shorts + platform exports, FFprobe/FFmpeg objective QC, SQLite state persistence, budget optimization, resumable manual handoff).

## 2. Gemini Chat (`https://gemini.google.com/app`) — Observed
- **Account & Tier**: Signed in (`Plus`), usage meter accessible at `gemini.google.com/usage`.
- **Models**: `Auto`, `4 Hydrogen`, `4 Neon`, `4 Carbon`; `Thinking level` (`Low`, `Medium`, `High`).
- **Tools**: `Deep Research`, `Canvas`, `Search Google`, `Create image`, `Create video`, `Create music`, `Customise` (Skills replacing legacy Gems).
- **Prompt Automation**: Submitted prompt and read clean JSON response `{"status": "ok", "capability": "gemini_chat_verified"}` from the DOM.
- **Upload Menu Note**: `Upload files` advertises *"Documents, data, code files"* — direct `.mp4` upload in Gemini Chat UI still needs explicit verification (frame-grid + transcript fallback is already implemented).

## 3. Google Flow (`https://labs.google/fx/tools/flow` → `https://flow.google.com/`) — Observed
- **Credits & Entitlements**: `250 Google Flow credits` (`50 daily` non-rollover + `200/mo` Plus). `Visible watermarking` is forced on in this region.
- **Image Models (0 credits / Free!)**:
  - `Nano Banana 2 Lite` (0 credits)
  - `Nano Banana 2.1` (0 credits)
  - `Nano Banana 3` (0 credits; up to 14 reference images, 1k/2k, Thinking levels, 14 aspect ratios, x1–x4)
- **Video Models**:
  - `Omni 1.2 Flash`: `360p` = 1 credit/sec (1–10s), +2/s (11–15s); `720p` = 3 credits/sec (1–10s), +6/s (11–15s).
  - `Veo 3.1 - Lite`: 8s 720p = **10 credits** per output.
  - `1080p` video upsampling in Flow UI: **0 credits** (1–10s).
- **Audio / Voices / Consistency**:
  - Built-in `Voices` ingredient tab (`Achernar`, `Charon`, `Fenrir`, `Aoede`, etc.) with `Sample dialogue`, `Customise performance`, and `Add to prompt`.
  - `Frames` (Start/End frames), `Ingredients` (`Characters`, `Style`, `Images`, `Videos`, `Voices`, `Avatars`), `Flow Agent`, and `Flow Tools`.
  - `Download scene` button visible in Scene Builder.

## 4. Pending for Next Session
1. Update `config/settings.yaml` and `BudgetManager` unit costs to match the observed Flow pricing (`image_nano_banana: 0`, `video_clip_veo_lite: 10`, `video_clip_omni_720p_8s: 24`).
2. Run a live 3-scene proof-of-concept pilot for **The Boy Who Asked Death Its Greatest Secret — Nachiketa and the Katha Upanishad** using Gemini Chat + Google Flow (`Nano Banana 3` + `Veo 3.1 - Lite` / `Omni 1.2 Flash`), test Flow asset download + voice continuity + Gemini video/frame inspection, and inspect the rendered output in the Streamlit dashboard.
