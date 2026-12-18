from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from core.models import ChannelProfile, ShortSpec, Timeline
from production.subtitles.generator import format_srt_timestamp


def _ffmpeg_filter_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace(":", "\\:")


class ShortsGenerator:
    """Builds standalone 9:16 vertical Shorts/Reels from existing long-form scene assets."""

    def __init__(self, ffmpeg_bin: str | Path, ffprobe_bin: str | Path) -> None:
        self.ffmpeg_bin = str(ffmpeg_bin)
        self.ffprobe_bin = str(ffprobe_bin)

    def _build_short_srt(self, short: ShortSpec, srt_path: Path) -> Path:
        lines_data = [ln.strip() for ln in short.caption_lines if ln.strip()]
        if not lines_data:
            lines_data = [short.standalone_hook, short.narrative_summary]
        total = max(6.0, short.duration_seconds)
        step = total / max(1, len(lines_data))
        srt_lines: list[str] = []
        for idx, text in enumerate(lines_data, start=1):
            start = (idx - 1) * step
            end = min(total, idx * step)
            srt_lines.extend(
                [
                    str(idx),
                    f"{format_srt_timestamp(start)} --> {format_srt_timestamp(end)}",
                    text,
                    "",
                ]
            )
        srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
        return srt_path

    def render_short(
        self,
        short: ShortSpec,
        timeline: Timeline,
        long_form_video: Path,
        output_dir: Path,
        channel: ChannelProfile,
    ) -> ShortSpec:
        output_dir.mkdir(parents=True, exist_ok=True)
        srt_path = output_dir / f"{short.short_id}.srt"
        self._build_short_srt(short, srt_path)

        # Find source span from timeline segments matching source_scene_ids
        matching = [s for s in timeline.segments if s.scene_id in set(short.source_scene_ids)]
        if matching:
            start_s = matching[0].start_seconds
            end_s = matching[-1].start_seconds + matching[-1].duration_seconds
            span_dur = max(6.0, min(58.0, end_s - start_s))
        else:
            start_s = max(0.0, short.start_seconds)
            span_dur = max(6.0, min(58.0, short.duration_seconds))

        # Clamp start_s against total timeline duration
        if timeline.total_duration_seconds > 0:
            start_s = min(start_s, max(0.0, timeline.total_duration_seconds - 5.0))
            span_dur = min(span_dur, max(3.0, timeline.total_duration_seconds - start_s))

        short.duration_seconds = round(span_dur, 2)
        srt_esc = _ffmpeg_filter_path(srt_path)

        # Intelligent 9:16 crop/reframe (1080x1920) with subtle vertical framing + readable center-bottom captions
        # Keeps central subject cleanly framed without harsh stretching.
        vf = (
            "scale=-2:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920:(iw-1080)/2:0,"
            f"subtitles='{srt_esc}':force_style='FontName=Arial,FontSize=18,Alignment=2,"
            "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=1,MarginV=180',"
            "format=yuv420p"
        )

        master_path = output_dir / f"{short.short_id}_master_9x16.mp4"
        subprocess.run(
            [
                self.ffmpeg_bin,
                "-y",
                "-ss",
                f"{start_s:.2f}",
                "-t",
                f"{span_dur:.2f}",
                "-i",
                str(long_form_video),
                "-vf",
                vf,
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                str(master_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

        short.output_video_path = str(master_path)
        # Export platform-named copies (identical 1080x1920 H.264/AAC spec meets YT Shorts, IG Reels, FB Reels)
        exports: dict[str, str] = {}
        for platform in ("youtube_shorts", "instagram_reels", "facebook_reels"):
            p_out = output_dir / f"{short.short_id}_{platform}.mp4"
            shutil.copy2(master_path, p_out)
            exports[platform] = str(p_out)
        short.platform_exports = exports
        return short
