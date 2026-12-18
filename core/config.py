from __future__ import annotations

import os
from pathlib import Path
from typing import Any
import yaml

from core.models import ChannelProfile


WORKSPACE_ROOT = Path(__file__).resolve().parent.parent


def load_settings(settings_path: Path | None = None) -> dict[str, Any]:
    path = settings_path or (WORKSPACE_ROOT / "config" / "settings.yaml")
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    # Resolve relative paths against WORKSPACE_ROOT and keep caches on F: / workspace
    paths = data.setdefault("paths", {})
    for key in (
        "workspace_root",
        "channels_dir",
        "projects_dir",
        "prompts_dir",
        "db_path",
        "cache_dir",
        "tools_dir",
        "ffmpeg_bin",
        "ffprobe_bin",
    ):
        val = paths.get(key)
        if val:
            p = Path(val)
            if not p.is_absolute():
                paths[key] = str((WORKSPACE_ROOT / p).resolve())

    # Ensure HuggingFace / model caches stay inside workspace .cache (not C: drive)
    cache_dir = Path(paths.get("cache_dir", WORKSPACE_ROOT / ".cache"))
    cache_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HF_HOME", str(cache_dir / "huggingface"))
    os.environ.setdefault("TORCH_HOME", str(cache_dir / "torch"))

    audio = data.setdefault("audio", {})
    for key in ("kokoro_model_dir", "pronunciation_dict_path"):
        val = audio.get(key)
        if val:
            p = Path(val)
            if not p.is_absolute():
                audio[key] = str((WORKSPACE_ROOT / p).resolve())

    return data


def load_channel_profiles(channels_dir: Path | None = None) -> dict[str, ChannelProfile]:
    cdir = channels_dir or (WORKSPACE_ROOT / "channels")
    cdir.mkdir(parents=True, exist_ok=True)
    profiles: dict[str, ChannelProfile] = {}
    for file_path in sorted(cdir.glob("*.yaml")) + sorted(cdir.glob("*.yml")):
        with open(file_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        profile = ChannelProfile(**raw)
        profiles[profile.channel_id] = profile
    return profiles


def save_channel_profile(profile: ChannelProfile, channels_dir: Path | None = None) -> Path:
    cdir = channels_dir or (WORKSPACE_ROOT / "channels")
    cdir.mkdir(parents=True, exist_ok=True)
    target = cdir / f"{profile.channel_id}.yaml"
    with open(target, "w", encoding="utf-8") as f:
        yaml.safe_dump(profile.model_dump(mode="json"), f, sort_keys=False, allow_unicode=True)
    return target


def load_pronunciation_dict(dict_path: Path | None = None) -> dict[str, str]:
    path = dict_path or (WORKSPACE_ROOT / "config" / "pronunciation_dict.yaml")
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return {str(k): str(v) for k, v in (data.get("terms") or {}).items()}
