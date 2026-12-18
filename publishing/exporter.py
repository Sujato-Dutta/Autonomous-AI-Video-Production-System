from __future__ import annotations

import json
import shutil
from pathlib import Path

from core.models import ProductionManifest


class PublishingExporter:
    """Packages approved episode assets and generates a YouTube Studio publishing handoff guide."""

    def export_package(self, manifest: ProductionManifest) -> Path:
        project_dir = Path(manifest.project_dir)
        export_dir = project_dir / "export"
        export_dir.mkdir(parents=True, exist_ok=True)

        if manifest.final_video_path and Path(manifest.final_video_path).exists():
            shutil.copy2(manifest.final_video_path, export_dir / "final_video.mp4")

        thumbs_out = export_dir / "thumbnails"
        thumbs_out.mkdir(exist_ok=True)
        for t in manifest.thumbnails:
            if t.final_image_path and Path(t.final_image_path).exists():
                shutil.copy2(t.final_image_path, thumbs_out / Path(t.final_image_path).name)

        shorts_out = export_dir / "shorts"
        shorts_out.mkdir(exist_ok=True)
        for s in manifest.shorts:
            if s.output_video_path and Path(s.output_video_path).exists():
                shutil.copy2(s.output_video_path, shorts_out / Path(s.output_video_path).name)

        # Write copy-pasteable YouTube Studio metadata sheet
        pub = manifest.publishing
        if pub:
            md_lines = [
                f"# YouTube Studio Publishing Handoff — {pub.recommended_title}",
                "",
                "## Recommended Title",
                pub.recommended_title,
                "",
                "## Alternative Titles",
                *[f"- {t}" for t in pub.five_titles],
                "",
                "## Recommended Thumbnail",
                f"- Variant ID: `{pub.recommended_thumbnail_id}`",
                f"- Rationale: {pub.title_thumbnail_rationale}",
                "",
                "## Description",
                pub.description,
                "",
                "## Chapters",
                *[f"- {c.get('time', '00:00')} {c.get('title', '')}" for c in pub.chapters],
                "",
                "## Hashtags",
                " ".join(pub.hashtags),
                "",
                "## Search Keywords",
                ", ".join(pub.search_keywords),
                "",
                "## Pinned Comment",
                pub.pinned_comment,
                "",
                "## Policy & Synthetic Content Disclosure",
                pub.disclosure_note,
                "",
                "## Shorts & Reels Upload Queue",
            ]
            for s in manifest.shorts:
                md_lines.extend(
                    [
                        f"### {s.short_id}: {s.title}",
                        f"- Hook: {s.standalone_hook}",
                        f"- File: `{s.output_video_path}`",
                        f"- Description: {s.description}",
                        f"- Hashtags: {' '.join(s.hashtags)}",
                        "",
                    ]
                )
            (export_dir / "youtube_studio_handoff.md").write_text("\n".join(md_lines), encoding="utf-8")
            (export_dir / "metadata.json").write_text(
                json.dumps(pub.model_dump(mode="json"), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

        manifest.exported_package_path = str(export_dir)
        return export_dir
