from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from core.models import Timeline

logger = logging.getLogger(__name__)


def format_srt_timestamp(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours = ms_total // 3_600_000
    ms_total %= 3_600_000
    minutes = ms_total // 60_000
    ms_total %= 60_000
    secs = ms_total // 1000
    ms = ms_total % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


class SubtitleGenerator:
    """Generates SRT subtitles using Faster Whisper with deterministic script-timing fallback."""

    def __init__(
        self,
        model_size: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
        download_root: str | Path | None = None,
        ffmpeg_bin: str | Path = "ffmpeg",
    ) -> None:
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.download_root = str(download_root) if download_root else None
        self.ffmpeg_bin = str(ffmpeg_bin)
        self._model = None

    def _decode_to_16k_mono(self, audio_or_video_path: Path) -> np.ndarray:
        """Decode audio/video to 16kHz mono float32 via FFmpeg (avoids PyAV metadata_errors mismatch)."""
        res = subprocess.run(
            [
                self.ffmpeg_bin,
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(audio_or_video_path),
                "-f",
                "f32le",
                "-acodec",
                "pcm_f32le",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-",
            ],
            check=True,
            capture_output=True,
        )
        return np.frombuffer(res.stdout, dtype=np.float32)

    def _get_model(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
                download_root=self.download_root,
            )
        return self._model

    def generate_from_audio(
        self,
        audio_or_video_path: Path,
        output_srt_path: Path,
        language: str = "en",
    ) -> tuple[Path, str]:
        output_srt_path.parent.mkdir(parents=True, exist_ok=True)
        model = self._get_model()
        audio_array = self._decode_to_16k_mono(audio_or_video_path)
        segments, _info = model.transcribe(
            audio_array,
            language=language,
            beam_size=2,
            vad_filter=True,
        )
        lines: list[str] = []
        transcript_parts: list[str] = []
        idx = 1
        for seg in segments:
            text = seg.text.strip()
            if not text:
                continue
            lines.append(f"{idx}")
            lines.append(f"{format_srt_timestamp(seg.start)} --> {format_srt_timestamp(seg.end)}")
            lines.append(text)
            lines.append("")
            transcript_parts.append(text)
            idx += 1

        output_srt_path.write_text("\n".join(lines), encoding="utf-8")
        return output_srt_path, " ".join(transcript_parts)

    def generate_from_timeline_script(
        self,
        timeline: Timeline,
        scene_narrations: dict[str, str],
        output_srt_path: Path,
    ) -> tuple[Path, str]:
        """Deterministic fallback aligning original script text to timeline segments."""
        output_srt_path.parent.mkdir(parents=True, exist_ok=True)
        lines: list[str] = []
        transcript_parts: list[str] = []
        idx = 1
        cursor = 0.0
        for seg in timeline.segments:
            text = (scene_narrations.get(seg.scene_id) or "").strip()
            if text:
                # Split long narration into ~12-word readable caption chunks
                words = text.split()
                chunks = [" ".join(words[i : i + 12]) for i in range(0, len(words), 12)]
                usable_dur = max(1.0, seg.duration_seconds - 0.6)
                chunk_dur = usable_dur / max(1, len(chunks))
                for c_idx, chunk in enumerate(chunks):
                    start = cursor + c_idx * chunk_dur
                    end = min(cursor + usable_dur, start + chunk_dur)
                    lines.append(f"{idx}")
                    lines.append(f"{format_srt_timestamp(start)} --> {format_srt_timestamp(end)}")
                    lines.append(chunk)
                    lines.append("")
                    transcript_parts.append(chunk)
                    idx += 1
            cursor += max(0.5, seg.duration_seconds - 0.4)

        output_srt_path.write_text("\n".join(lines), encoding="utf-8")
        return output_srt_path, " ".join(transcript_parts)
