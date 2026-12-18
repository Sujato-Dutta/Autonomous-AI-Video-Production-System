from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from core.models import Timeline


class ObjectiveQualityInspector:
    """Runs deterministic FFprobe/FFmpeg integrity, audio, silence, and black-frame checks."""

    def __init__(
        self,
        ffmpeg_bin: str | Path,
        ffprobe_bin: str | Path,
        min_audio_rms_db: float = -45.0,
        max_silence_ratio: float = 0.35,
    ) -> None:
        self.ffmpeg_bin = str(ffmpeg_bin)
        self.ffprobe_bin = str(ffprobe_bin)
        self.min_audio_rms_db = min_audio_rms_db
        self.max_silence_ratio = max_silence_ratio

    def inspect(self, video_path: Path, timeline: Timeline | None = None) -> dict[str, Any]:
        results: dict[str, Any] = {
            "exists": video_path.exists(),
            "corrupted": False,
            "has_video": False,
            "has_audio": False,
            "duration_seconds": 0.0,
            "expected_duration_seconds": timeline.total_duration_seconds if timeline else None,
            "duration_diff_seconds": None,
            "mean_volume_db": None,
            "max_volume_db": None,
            "silence_duration_seconds": 0.0,
            "silence_ratio": 0.0,
            "black_frame_segments": 0,
            "issues": [],
            "passed": True,
        }
        if not video_path.exists():
            results["corrupted"] = True
            results["passed"] = False
            results["issues"].append("Rendered video file does not exist.")
            return results

        # 1. Stream & container probe
        try:
            probe = subprocess.run(
                [
                    self.ffprobe_bin,
                    "-v",
                    "error",
                    "-print_format",
                    "json",
                    "-show_format",
                    "-show_streams",
                    str(video_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            info = json.loads(probe.stdout)
        except Exception as exc:
            results["corrupted"] = True
            results["passed"] = False
            results["issues"].append(f"FFprobe failed: {exc}")
            return results

        streams = info.get("streams", [])
        v_streams = [s for s in streams if s.get("codec_type") == "video"]
        a_streams = [s for s in streams if s.get("codec_type") == "audio"]
        results["has_video"] = len(v_streams) > 0
        results["has_audio"] = len(a_streams) > 0
        duration = float((info.get("format") or {}).get("duration") or 0.0)
        results["duration_seconds"] = round(duration, 2)

        if not results["has_video"] or duration <= 0.5:
            results["corrupted"] = True
            results["passed"] = False
            results["issues"].append("Missing video stream or invalid duration.")

        if not results["has_audio"]:
            results["passed"] = False
            results["issues"].append("Missing audio stream.")

        # Check duration difference accounting for crossfade overlaps
        if timeline and timeline.segments:
            overlap = max(0, len(timeline.segments) - 1) * 0.4
            expected = max(1.0, timeline.total_duration_seconds - overlap)
            results["expected_duration_seconds"] = round(expected, 2)
            diff = abs(duration - expected)
            results["duration_diff_seconds"] = round(diff, 2)
            if diff > max(3.0, expected * 0.15):
                results["issues"].append(f"Duration mismatch: actual {duration:.1f}s vs expected ~{expected:.1f}s.")

        # 2. Volume + silence + blackdetect pass
        if results["has_video"] and results["has_audio"]:
            diag = subprocess.run(
                [
                    self.ffmpeg_bin,
                    "-i",
                    str(video_path),
                    "-vf",
                    "blackdetect=d=1.0:pix_th=0.10",
                    "-af",
                    "volumedetect,silencedetect=noise=-40dB:d=1.5",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
            )
            stderr = diag.stderr or ""
            mean_m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", stderr)
            max_m = re.search(r"max_volume:\s*([-\d.]+)\s*dB", stderr)
            if mean_m:
                results["mean_volume_db"] = float(mean_m.group(1))
                if results["mean_volume_db"] < self.min_audio_rms_db:
                    results["passed"] = False
                    results["issues"].append(f"Audio too quiet (mean {results['mean_volume_db']} dB).")
            if max_m:
                results["max_volume_db"] = float(max_m.group(1))

            silence_durs = [float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", stderr)]
            total_silence = sum(silence_durs)
            results["silence_duration_seconds"] = round(total_silence, 2)
            if duration > 0:
                ratio = total_silence / duration
                results["silence_ratio"] = round(ratio, 3)
                if ratio > self.max_silence_ratio:
                    results["issues"].append(f"High silence ratio detected ({ratio:.0%}).")

            blacks = re.findall(r"black_start:", stderr)
            results["black_frame_segments"] = len(blacks)
            if len(blacks) > 0:
                results["issues"].append(f"Detected {len(blacks)} extended black-frame segment(s) >= 1.0s.")

        if any("Missing" in i or "too quiet" in i or "FFprobe failed" in i for i in results["issues"]):
            results["passed"] = False
        return results
