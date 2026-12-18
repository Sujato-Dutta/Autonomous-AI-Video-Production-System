from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from core.models import ChannelProfile, ThumbnailVariant


YOUTUBE_THUMB_SIZE = (1280, 720)


def _load_font(size: int, preferred_name: str = "Georgia") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        f"C:/Windows/Fonts/{preferred_name.lower()}b.ttf",
        f"C:/Windows/Fonts/{preferred_name.lower()}.ttf",
        "C:/Windows/Fonts/georgiab.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ]
    for c in candidates:
        p = Path(c)
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return tuple(int(s[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
        except ValueError:
            pass
    return fallback


class ThumbnailComposer:
    """Produces YouTube-compliant 1280x720 thumbnails with crisp mobile-legible Pillow typography."""

    def compose(
        self,
        variant: ThumbnailVariant,
        raw_image_path: Path,
        output_path: Path,
        channel: ChannelProfile,
    ) -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img = Image.open(raw_image_path).convert("RGBA")

        # Cover-crop to 1280x720
        target_w, target_h = YOUTUBE_THUMB_SIZE
        scale = max(target_w / img.width, target_h / img.height)
        resized = img.resize((int(img.width * scale), int(img.height * scale)), Image.Resampling.LANCZOS)
        left = (resized.width - target_w) // 2
        top = (resized.height - target_h) // 2
        canvas = resized.crop((left, top, left + target_w, top + target_h))

        # Subtle contrast & saturation polish for mobile legibility
        canvas = ImageEnhance.Contrast(canvas).enhance(1.10)
        canvas = ImageEnhance.Color(canvas).enhance(1.08)

        # Left/bottom dark gradient scrim so overlay typography pops cleanly
        scrim = Image.new("RGBA", YOUTUBE_THUMB_SIZE, (0, 0, 0, 0))
        scrim_draw = ImageDraw.Draw(scrim)
        sec_rgb = _hex_to_rgb(channel.brand_colors.get("secondary", "#12172A"), (18, 23, 42))
        for x in range(int(target_w * 0.58)):
            alpha = int(205 * (1.0 - x / (target_w * 0.58)) ** 1.3)
            scrim_draw.line([(x, 0), (x, target_h)], fill=(*sec_rgb, alpha))
        for y in range(int(target_h * 0.65), target_h):
            alpha = int(170 * ((y - target_h * 0.65) / (target_h * 0.35)))
            scrim_draw.line([(0, y), (target_w, y)], fill=(*sec_rgb, alpha))

        canvas = Image.alpha_composite(canvas, scrim)
        draw = ImageDraw.Draw(canvas)

        # Render concise bold overlay text (max 2-4 words per line)
        text = (variant.overlay_text or "").strip().upper()
        if text:
            words = text.split()
            lines: list[str] = []
            if len(words) <= 2:
                lines = words
            else:
                mid = (len(words) + 1) // 2
                lines = [" ".join(words[:mid]), " ".join(words[mid:])]

            font_name = channel.brand_fonts.get("heading", "Georgia")
            font = _load_font(86 if len(lines) <= 2 else 74, font_name)
            primary_rgb = _hex_to_rgb(channel.brand_colors.get("primary", "#D4AF37"), (212, 175, 55))
            text_rgb = _hex_to_rgb(channel.brand_colors.get("text", "#F5F1E6"), (245, 241, 230))

            y_cursor = 180
            for idx, line in enumerate(lines):
                color = primary_rgb if idx == len(lines) - 1 else text_rgb
                # Drop shadow + dark stroke for maximum contrast
                draw.text(
                    (66, y_cursor + 5),
                    line,
                    font=font,
                    fill=(0, 0, 0, 210),
                )
                draw.text(
                    (62, y_cursor),
                    line,
                    font=font,
                    fill=(*color, 255),
                    stroke_width=4,
                    stroke_fill=(12, 14, 24, 240),
                )
                y_cursor += 105

        # Subtle channel accent bar on left edge
        accent_rgb = _hex_to_rgb(channel.brand_colors.get("primary", "#D4AF37"), (212, 175, 55))
        draw.rectangle([(0, 0), (14, target_h)], fill=(*accent_rgb, 255))

        final_rgb = canvas.convert("RGB")
        final_rgb.save(output_path, format="JPEG", quality=92, optimize=True)
        return output_path
