from __future__ import annotations

import logging
import textwrap
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from core.models import SceneSpec, VisualConsistencyGuide
from providers.base import ManualHandoffRequired, VisualGenerationProvider

logger = logging.getLogger(__name__)

ASSET_EXTENSIONS = (".mp4", ".mov", ".webm", ".png", ".jpg", ".jpeg", ".webp")


def find_existing_asset(directory: Path, stem: str) -> Path | None:
    for ext in ASSET_EXTENSIONS:
        candidate = directory / f"{stem}{ext}"
        if candidate.exists() and candidate.stat().st_size > 0:
            return candidate
    return None


class GoogleFlowOrHandoffProvider(VisualGenerationProvider):
    """
    Google Flow provider supporting cached/imported assets and resumable prompt handoff.
    Live browser selectors are driven by Antigravity browser agent or user import into assets/incoming/.
    """

    def __init__(self, flow_url: str = "https://labs.google/fx/tools/flow") -> None:
        self.flow_url = flow_url

    def get_available_credits(self) -> int | None:
        # Returns None unless directly observed from live Flow session
        return None

    def _write_flow_prompt_sheet(
        self,
        scene: SceneSpec,
        guide: VisualConsistencyGuide,
        assets_dir: Path,
        aspect_ratio: str,
    ) -> Path:
        handoff_dir = assets_dir.parent / "handoffs"
        handoff_dir.mkdir(parents=True, exist_ok=True)
        prompt_path = handoff_dir / f"flow_{scene.scene_id}_prompt.txt"
        body = (
            f"Scene ID: {scene.scene_id} ({scene.title})\n"
            f"Asset Type: {scene.asset_type} | Recommended Model: {scene.model_tier} | Aspect Ratio: {aspect_ratio}\n"
            f"Art Direction: {guide.art_direction}\n"
            f"Lighting: {guide.lighting_style}\n\n"
            f"Visual Prompt:\n{scene.visual_prompt}\n\n"
            f"Motion Prompt:\n{scene.motion_prompt or scene.camera_movement}\n\n"
            f"Save downloaded asset as: {assets_dir / scene.scene_id}.mp4 (or .png)\n"
        )
        prompt_path.write_text(body, encoding="utf-8")
        return prompt_path

    def generate_scene_visual(
        self,
        scene: SceneSpec,
        guide: VisualConsistencyGuide,
        assets_dir: Path,
        aspect_ratio: str = "16:9",
    ) -> tuple[Path, int | None]:
        assets_dir.mkdir(parents=True, exist_ok=True)
        incoming_dir = assets_dir / "incoming"
        incoming_dir.mkdir(parents=True, exist_ok=True)

        # 1. Reuse already-generated/cached asset
        cached = find_existing_asset(assets_dir, scene.scene_id)
        if cached:
            return cached, 0

        # 2. Check incoming drop folder (downloaded from Google Flow)
        imported = find_existing_asset(incoming_dir, scene.scene_id)
        if imported:
            dest = assets_dir / imported.name
            imported.replace(dest)
            return dest, None

        # 3. Write Flow prompt instruction sheet & pause cleanly for Flow generation / download
        prompt_path = self._write_flow_prompt_sheet(scene, guide, assets_dir, aspect_ratio)
        raise ManualHandoffRequired(
            stage=f"flow_asset_{scene.scene_id}",
            prompt_path=prompt_path,
            instructions=(
                f"Generate {scene.scene_id} ({scene.asset_type}) in Google Flow ({self.flow_url}) "
                f"and save the downloaded file to {assets_dir / (scene.scene_id + '.mp4')} (or .png)."
            ),
            expected_output_path=assets_dir / f"{scene.scene_id}.mp4",
        )

    def generate_image(
        self,
        prompt: str,
        output_path: Path,
        aspect_ratio: str = "16:9",
    ) -> tuple[Path, int | None]:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if output_path.exists() and output_path.stat().st_size > 0:
            return output_path, 0

        # Check alternate extensions with same stem
        existing = find_existing_asset(output_path.parent, output_path.stem)
        if existing:
            return existing, 0

        handoff_dir = output_path.parent.parent / "handoffs"
        handoff_dir.mkdir(parents=True, exist_ok=True)
        prompt_path = handoff_dir / f"flow_image_{output_path.stem}_prompt.txt"
        prompt_path.write_text(
            f"Aspect Ratio: {aspect_ratio}\nTarget File: {output_path}\n\nPrompt:\n{prompt}\n",
            encoding="utf-8",
        )
        raise ManualHandoffRequired(
            stage=f"flow_image_{output_path.stem}",
            prompt_path=prompt_path,
            instructions=f"Generate image in Google Flow / Nano Banana and save to {output_path}.",
            expected_output_path=output_path,
        )


class MockVisualProvider(VisualGenerationProvider):
    """Creates local cinematic gradient plates with scene metadata for automated tests."""

    PALETTES = [
        ((18, 23, 42), (212, 175, 55)),
        ((28, 18, 36), (232, 111, 58)),
        ((12, 30, 38), (120, 195, 185)),
    ]

    def get_available_credits(self) -> int | None:
        return 1000

    def _render_plate(self, title: str, subtitle: str, out_path: Path, idx: int = 0) -> Path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        w, h = 1280, 720
        bg_top, accent = self.PALETTES[idx % len(self.PALETTES)]
        img = Image.new("RGB", (w, h), bg_top)
        draw = ImageDraw.Draw(img)

        # Smooth vertical atmospheric gradient + soft glowing sun/halo orb
        for y in range(h):
            t = y / h
            r = int(bg_top[0] * (1 - t * 0.4) + accent[0] * (t * 0.25))
            g = int(bg_top[1] * (1 - t * 0.4) + accent[1] * (t * 0.25))
            b = int(bg_top[2] * (1 - t * 0.4) + accent[2] * (t * 0.25))
            draw.line([(0, y), (w, y)], fill=(min(255, r), min(255, g), min(255, b)))

        cx, cy = w // 2, int(h * 0.44)
        for radius in range(210, 20, -15):
            alpha_f = (220 - radius) / 220.0
            col = tuple(int(bg_top[i] * (1 - alpha_f * 0.6) + accent[i] * (alpha_f * 0.6)) for i in range(3))
            draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=col)

        font = ImageFont.load_default()
        draw.text((80, 560), title[:60], fill=(245, 241, 230), font=font)
        wrapped = textwrap.shorten(subtitle, width=90, placeholder="...")
        draw.text((80, 590), wrapped, fill=accent, font=font)
        img.save(out_path, format="PNG")
        return out_path

    def generate_scene_visual(
        self,
        scene: SceneSpec,
        guide: VisualConsistencyGuide,
        assets_dir: Path,
        aspect_ratio: str = "16:9",
    ) -> tuple[Path, int | None]:
        out = assets_dir / f"{scene.scene_id}.png"
        self._render_plate(scene.title, scene.visual_prompt, out, idx=scene.sequence_number)
        return out, 0

    def generate_image(
        self,
        prompt: str,
        output_path: Path,
        aspect_ratio: str = "16:9",
    ) -> tuple[Path, int | None]:
        out = output_path.with_suffix(".png")
        self._render_plate(output_path.stem, prompt, out, idx=1)
        return out, 0
