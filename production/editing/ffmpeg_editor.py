from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from core.models import ChannelProfile, ScriptPackage, Timeline, TimelineSegment
from providers.base import EditingEngine


def _ffmpeg_filter_path(path: Path) -> str:
    """Escape Windows backslashes and drive colons for FFmpeg filter arguments."""
    return str(path.resolve()).replace("\\", "/").replace(":", "\\:")


def probe_media(ffprobe_bin: str | Path, media_path: Path) -> dict[str, Any]:
    cmd = [
        str(ffprobe_bin),
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(media_path),
    ]
    res = subprocess.run(cmd, check=True, capture_output=True, text=True)
    return json.loads(res.stdout)


def get_media_duration(ffprobe_bin: str | Path, media_path: Path) -> float:
    info = probe_media(ffprobe_bin, media_path)
    fmt = info.get("format", {})
    if "duration" in fmt:
        return float(fmt["duration"])
    for stream in info.get("streams", []):
        if "duration" in stream:
            return float(stream["duration"])
    return 0.0


def build_timeline_from_script(
    script: ScriptPackage,
    channel: ChannelProfile,
    resolution: str = "1920x1080",
    fps: int = 30,
    music_bed_path: str | None = None,
    music_license_note: str = "",
) -> Timeline:
    segments: list[TimelineSegment] = []
    cursor = 0.0
    for scene in sorted(script.scenes, key=lambda s: s.sequence_number):
        if not scene.asset_path:
            continue
        is_still = Path(scene.asset_path).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
        # Sync scene duration to actual narration audio duration + 0.8s breathing pause
        dur = scene.duration_seconds
        if scene.audio_duration_seconds and scene.audio_duration_seconds > 0:
            dur = max(3.0, round(scene.audio_duration_seconds + 0.8, 2))
        segments.append(
            TimelineSegment(
                scene_id=scene.scene_id,
                media_path=scene.asset_path,
                audio_path=scene.audio_path,
                is_still_image=is_still,
                start_seconds=round(cursor, 2),
                duration_seconds=dur,
                camera_movement=scene.camera_movement,
                transition_in=scene.transition_in,
                transition_out=scene.transition_out,
                transition_duration_s=0.5,
                color_grade_preset="cinematic_warm",
            )
        )
        cursor += dur

    return Timeline(
        resolution=resolution,
        fps=fps,
        segments=segments,
        music_bed_path=music_bed_path,
        music_license_note=music_license_note,
        total_duration_seconds=round(cursor, 2),
        intro_title=script.title_working,
        outro_text=channel.name,
    )


class FFmpegEditingEngine(EditingEngine):
    """Deterministic local FFmpeg video assembler with Ken Burns animation, ducking, and subtitles."""

    def __init__(self, ffmpeg_bin: str | Path, ffprobe_bin: str | Path) -> None:
        self.ffmpeg_bin = str(ffmpeg_bin)
        self.ffprobe_bin = str(ffprobe_bin)

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.ffmpeg_bin, "-y", *args],
            check=True,
            capture_output=True,
            text=True,
        )

    def _ken_burns_filter(
        self,
        movement: str,
        width: int,
        height: int,
        frames: int,
        fps: int,
        color_preset: str,
    ) -> str:
        # Slight oversampling for smooth panning/zooming without overwhelming low-core CPUs
        ow = int(width * 1.35) // 2 * 2
        oh = int(height * 1.35) // 2 * 2
        pre_scale = f"scale={ow}:{oh}:force_original_aspect_ratio=increase,crop={ow}:{oh}"
        if movement == "zoom_out":
            zp = f"zoompan=z='max(1.18-0.18*on/{frames},1.0)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
        elif movement == "pan_left":
            zp = f"zoompan=z='1.12':x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
        elif movement == "pan_right":
            zp = f"zoompan=z='1.12':x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
        elif movement == "static":
            zp = f"zoompan=z='1.0':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
        else:
            # zoom_in / dolly_in
            zp = f"zoompan=z='min(1.0+0.15*on/{frames},1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"

        grade = ""
        if color_preset == "cinematic_warm":
            grade = ",eq=contrast=1.04:saturation=1.06:brightness=0.01"
        return f"{pre_scale},{zp}{grade},format=yuv420p"

    def _render_segment(
        self,
        seg: TimelineSegment,
        out_path: Path,
        width: int,
        height: int,
        fps: int,
    ) -> Path:
        frames = max(1, int(round(seg.duration_seconds * fps)))
        media_path = Path(seg.media_path)

        if seg.is_still_image:
            vf = self._ken_burns_filter(seg.camera_movement, width, height, frames, fps, seg.color_grade_preset)
            v_inputs = ["-loop", "1", "-i", str(media_path)]
            v_filter = f"[0:v]{vf}[vout]"
        else:
            v_inputs = ["-i", str(media_path)]
            clip_dur = max(0.5, get_media_duration(self.ffprobe_bin, media_path))
            pad_needed = max(0.0, seg.duration_seconds - clip_dur)
            pad_clause = f",tpad=stop_mode=clone:stop_duration={pad_needed:.3f}" if pad_needed > 0.05 else ""
            grade = ",eq=contrast=1.04:saturation=1.06" if seg.color_grade_preset == "cinematic_warm" else ""
            v_filter = (
                f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},fps={fps}{pad_clause},trim=duration={seg.duration_seconds:.3f},"
                f"setpts=PTS-STARTPTS{grade},format=yuv420p[vout]"
            )

        if seg.audio_path and Path(seg.audio_path).exists():
            inputs = [*v_inputs, "-i", str(seg.audio_path)]
            a_filter = (
                f"[1:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"apad=whole_dur={seg.duration_seconds:.3f},atrim=duration={seg.duration_seconds:.3f}[aout]"
            )
            filter_complex = f"{v_filter};{a_filter}"
        else:
            inputs = [*v_inputs, "-f", "lavfi", "-t", f"{seg.duration_seconds:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
            filter_complex = f"{v_filter};[1:a]acopy[aout]"

        self._run(
            [
                *inputs,
                "-filter_complex",
                filter_complex,
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-t",
                f"{seg.duration_seconds:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                str(out_path),
            ]
        )
        return out_path

    def render(self, timeline: Timeline, output_path: Path, burn_subtitles: bool = True) -> Path:
        if not timeline.segments:
            raise ValueError("Timeline has no segments to render.")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        work_dir = output_path.parent / "_render_tmp"
        work_dir.mkdir(parents=True, exist_ok=True)

        w_str, h_str = timeline.resolution.lower().split("x")
        width, height = int(w_str), int(h_str)

        rendered_segs: list[Path] = []
        for idx, seg in enumerate(timeline.segments):
            seg_out = work_dir / f"seg_{idx:03d}_{seg.scene_id}.mp4"
            self._render_segment(seg, seg_out, width, height, timeline.fps)
            rendered_segs.append(seg_out)

        # Concatenate segments with smooth xfade + acrossfade when multiple scenes exist
        joined_path = work_dir / "joined_raw.mp4"
        if len(rendered_segs) == 1:
            joined_path = rendered_segs[0]
        else:
            inputs: list[str] = []
            for p in rendered_segs:
                inputs.extend(["-i", str(p)])

            durations = [get_media_duration(self.ffprobe_bin, p) for p in rendered_segs]
            fade_d = 0.4
            filter_parts: list[str] = []
            v_prev = "[0:v]"
            a_prev = "[0:a]"
            cum_dur = durations[0]

            for i in range(1, len(rendered_segs)):
                offset = max(0.1, round(cum_dur - fade_d, 3))
                v_next = f"[v{i}]" if i < len(rendered_segs) - 1 else "[vcat]"
                a_next = f"[a{i}]" if i < len(rendered_segs) - 1 else "[acat]"
                filter_parts.append(
                    f"{v_prev}[{i}:v]xfade=transition=fade:duration={fade_d}:offset={offset}{v_next}"
                )
                filter_parts.append(f"{a_prev}[{i}:a]acrossfade=d={fade_d}{a_next}")
                v_prev = v_next
                a_prev = a_next
                cum_dur = offset + durations[i]

            self._run(
                [
                    *inputs,
                    "-filter_complex",
                    ";".join(filter_parts),
                    "-map",
                    "[vcat]",
                    "-map",
                    "[acat]",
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
                    str(joined_path),
                ]
            )

        # Optional background music ducking + loudness normalization + burned subtitles
        total_dur = get_media_duration(self.ffprobe_bin, joined_path)
        inputs = ["-i", str(joined_path)]
        v_chain = "[0:v]fade=t=in:st=0:d=0.5,fade=t=out:st={:.3f}:d=0.6".format(max(0.1, total_dur - 0.6))
        if burn_subtitles and timeline.subtitle_srt_path and Path(timeline.subtitle_srt_path).exists():
            srt_esc = _ffmpeg_filter_path(Path(timeline.subtitle_srt_path))
            v_chain += (
                f",subtitles='{srt_esc}':force_style='FontName=Arial,FontSize=20,"
                f"PrimaryColour=&H00F5F1E6,OutlineColour=&H0012172A,BorderStyle=1,Outline=2,Shadow=1,MarginV=36'"
            )
        v_chain += "[vfinal]"

        if timeline.music_bed_path and Path(timeline.music_bed_path).exists():
            inputs.extend(["-stream_loop", "-1", "-i", str(timeline.music_bed_path)])
            a_chain = (
                f"[1:a]aresample=48000,volume=0.18,atrim=duration={total_dur:.3f}[bgm];"
                f"[0:a]asplit=2[narr][sc];"
                f"[bgm][sc]sidechaincompress=threshold=0.02:ratio=6:attack=80:release=450[ducked];"
                f"[narr][ducked]amix=inputs=2:duration=first:dropout_transition=2,"
                f"loudnorm=I=-14:TP=-1.5:LRA=11[afinal]"
            )
        else:
            a_chain = "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[afinal]"

        self._run(
            [
                *inputs,
                "-filter_complex",
                f"{v_chain};{a_chain}",
                "-map",
                "[vfinal]",
                "-map",
                "[afinal]",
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
                str(output_path),
            ]
        )
        return output_path
