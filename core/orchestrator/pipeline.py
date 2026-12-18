from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable

from analytics.tracker import AnalyticsEngine
from core.budget_manager import BudgetExceededError, BudgetManager
from core.config import load_pronunciation_dict
from core.models import (
    ChannelProfile,
    ProductionManifest,
    ProductionRequest,
    ProductionStage,
    PublishingPackage,
    RunStatus,
    ShortSpec,
    ThumbnailVariant,
    utc_now_iso,
)
from core.state_manager import StateStore
from production.editing import FFmpegEditingEngine, build_timeline_from_script
from production.quality_control import ObjectiveQualityInspector
from production.shorts import ShortsGenerator
from production.subtitles import SubtitleGenerator
from production.thumbnails import ThumbnailComposer
from providers.base import (
    AudioGenerationProvider,
    CreativeIntelligenceProvider,
    ManualHandoffRequired,
    QuotaExhaustedError,
    ResearchProvider,
    VisualGenerationProvider,
)
from publishing.exporter import PublishingExporter

logger = logging.getLogger(__name__)


class ProductionOrchestrator:
    """
    Executes the 15-stage persistent, resumable Content Production Studio state machine.
    """

    def __init__(
        self,
        store: StateStore,
        budget_manager: BudgetManager,
        research_provider: ResearchProvider,
        creative_provider: CreativeIntelligenceProvider,
        visual_provider: VisualGenerationProvider,
        audio_provider: AudioGenerationProvider,
        settings: dict[str, Any],
        progress_callback: Callable[[ProductionStage, str], None] | None = None,
    ) -> None:
        self.store = store
        self.budget = budget_manager
        self.research_provider = research_provider
        self.creative_provider = creative_provider
        self.visual_provider = visual_provider
        self.audio_provider = audio_provider
        self.settings = settings
        self.progress_callback = progress_callback

        paths = settings.get("paths", {})
        ffmpeg_bin = paths.get("ffmpeg_bin", "ffmpeg")
        ffprobe_bin = paths.get("ffprobe_bin", "ffprobe")
        sub_cfg = settings.get("subtitles", {})
        qc_cfg = settings.get("quality_control", {})
        audio_cfg = settings.get("audio", {})

        self.editor = FFmpegEditingEngine(ffmpeg_bin, ffprobe_bin)
        self.subtitles = SubtitleGenerator(
            model_size=sub_cfg.get("whisper_model", "base"),
            device=sub_cfg.get("whisper_device", "cpu"),
            compute_type=sub_cfg.get("whisper_compute_type", "int8"),
            download_root=Path(paths.get("cache_dir", ".cache")) / "whisper",
            ffmpeg_bin=ffmpeg_bin,
        )
        self.qc_inspector = ObjectiveQualityInspector(
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=ffprobe_bin,
            min_audio_rms_db=float(qc_cfg.get("min_audio_rms_db", -45.0)),
            max_silence_ratio=float(qc_cfg.get("max_silence_ratio", 0.35)),
        )
        self.thumbnail_composer = ThumbnailComposer()
        self.shorts_generator = ShortsGenerator(ffmpeg_bin, ffprobe_bin)
        self.exporter = PublishingExporter()
        self.analytics = AnalyticsEngine(store)
        self.pronunciation_dict = load_pronunciation_dict(
            Path(audio_cfg["pronunciation_dict_path"]) if audio_cfg.get("pronunciation_dict_path") else None
        )

    def _notify(self, stage: ProductionStage, msg: str) -> None:
        logger.info("[%s] %s", stage.value, msg)
        if self.progress_callback:
            self.progress_callback(stage, msg)

    def _check_cancelled(self, manifest: ProductionManifest) -> None:
        if self.store.is_cancelled(manifest.episode_id):
            manifest.run_status = RunStatus.CANCELLED
            self.store.save_manifest(manifest)
            raise InterruptedError("Production cancelled by user.")

    def create_production(self, request: ProductionRequest, channel: ChannelProfile) -> ProductionManifest:
        return self.store.create_episode(
            request=request,
            channel=channel,
            correction_reserve_ratio=self.budget.correction_reserve_ratio,
        )

    def run_until_approval(self, episode_id: str) -> ProductionManifest:
        manifest = self.store.load_manifest(episode_id)
        if not manifest:
            raise KeyError(f"Episode {episode_id} not found.")

        manifest.run_status = RunStatus.RUNNING
        manifest.pending_handoffs = []
        self.store.save_manifest(manifest)

        try:
            stage_runners: list[tuple[ProductionStage, Callable[[ProductionManifest], None]]] = [
                (ProductionStage.RESEARCH_COMPLETED, self._stage_research),
                (ProductionStage.SCRIPT_GENERATED, self._stage_script),
                (ProductionStage.VERIFICATION_COMPLETED, self._stage_verification),
                (ProductionStage.STORYBOARD_FINALIZED, self._stage_storyboard),
                (ProductionStage.ASSETS_GENERATED, self._stage_assets),
                (ProductionStage.NARRATION_COMPLETED, self._stage_narration),
                (ProductionStage.VIDEO_RENDERED, self._stage_render_video),
                (ProductionStage.QUALITY_INSPECTED, self._stage_quality_inspect),
                (ProductionStage.CORRECTIONS_COMPLETED, self._stage_corrections),
                (ProductionStage.SHORTS_GENERATED, self._stage_shorts),
                (ProductionStage.PUBLISHING_PACKAGE_COMPLETED, self._stage_publishing_package),
                (ProductionStage.AWAITING_APPROVAL, self._stage_awaiting_approval),
            ]

            for stage, runner in stage_runners:
                self._check_cancelled(manifest)
                if stage in manifest.completed_stages:
                    continue
                self._notify(stage, f"Executing stage {stage.value}")
                runner(manifest)
                self.store.mark_stage_completed(manifest, stage)

            manifest.run_status = RunStatus.COMPLETED
            self.store.save_manifest(manifest)
            return manifest

        except ManualHandoffRequired as handoff:
            manifest.run_status = RunStatus.PAUSED_HANDOFF
            manifest.pending_handoffs = [
                {
                    "stage": handoff.stage,
                    "prompt_path": str(handoff.prompt_path),
                    "expected_output_path": str(handoff.expected_output_path),
                    "instructions": handoff.instructions,
                }
            ]
            self.store.save_manifest(manifest)
            self.store.log_event(manifest.episode_id, handoff.stage, "paused_handoff", handoff.instructions)
            return manifest

        except (QuotaExhaustedError, BudgetExceededError) as exc:
            manifest.run_status = RunStatus.PAUSED_QUOTA
            manifest.stage_errors[manifest.current_stage.value] = str(exc)
            self.store.save_manifest(manifest)
            self.store.log_event(manifest.episode_id, manifest.current_stage.value, "paused_quota", str(exc))
            return manifest

        except InterruptedError:
            manifest.run_status = RunStatus.CANCELLED
            self.store.save_manifest(manifest)
            return manifest

        except Exception as exc:
            manifest.run_status = RunStatus.FAILED
            manifest.stage_errors[manifest.current_stage.value] = str(exc)
            self.store.save_manifest(manifest)
            self.store.log_event(manifest.episode_id, manifest.current_stage.value, "failed", str(exc))
            raise

    def _stage_research(self, manifest: ProductionManifest) -> None:
        ep_dir = Path(manifest.project_dir)
        report = self.research_provider.research(manifest.request, manifest.channel, ep_dir)
        manifest.research = report
        (ep_dir / "research" / "research_report.json").write_text(
            report.model_dump_json(indent=2), encoding="utf-8"
        )

    def _stage_script(self, manifest: ProductionManifest) -> None:
        ep_dir = Path(manifest.project_dir)
        assert manifest.research is not None
        learnings = self.analytics.summarize_learnings(manifest.channel, self.creative_provider)
        script = self.creative_provider.generate_script(
            manifest.request,
            manifest.channel,
            manifest.research,
            learnings,
            ep_dir,
        )
        manifest.script = script
        (ep_dir / "script" / "script_package.json").write_text(
            script.model_dump_json(indent=2), encoding="utf-8"
        )
        (ep_dir / "script" / "narration_script.txt").write_text(
            script.full_narration_script, encoding="utf-8"
        )

    def _stage_verification(self, manifest: ProductionManifest) -> None:
        ep_dir = Path(manifest.project_dir)
        assert manifest.research is not None and manifest.script is not None
        report, revised = self.creative_provider.verify_script(
            manifest.channel,
            manifest.research,
            manifest.script,
            ep_dir,
        )
        manifest.verification = report
        if revised is not None:
            manifest.script = revised
            (ep_dir / "script" / "script_package.json").write_text(
                revised.model_dump_json(indent=2), encoding="utf-8"
            )
        (ep_dir / "research" / "verification_report.json").write_text(
            report.model_dump_json(indent=2), encoding="utf-8"
        )

    def _stage_storyboard(self, manifest: ProductionManifest) -> None:
        ep_dir = Path(manifest.project_dir)
        assert manifest.script is not None

        # Refresh live credit observation if available
        observed_avail = self.visual_provider.get_available_credits()
        if observed_avail is not None:
            manifest.budget.available_account_credits = observed_avail

        optimized_scenes, planned_credits = self.budget.optimize_scene_mix(
            manifest.script.scenes,
            manifest.budget,
            allow_reserve_usage=False,
        )
        manifest.script.scenes = optimized_scenes
        self.budget.ensure_can_spend(
            manifest.budget,
            planned_credits,
            include_reserve=False,
            context="storyboard_allocation",
        )
        (ep_dir / "storyboard" / "storyboard.json").write_text(
            json.dumps(
                {
                    "consistency_guide": manifest.script.consistency_guide.model_dump(mode="json"),
                    "scenes": [s.model_dump(mode="json") for s in manifest.script.scenes],
                    "planned_credits": planned_credits,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    def _stage_assets(self, manifest: ProductionManifest) -> None:
        ep_dir = Path(manifest.project_dir)
        assets_dir = ep_dir / "assets"
        assert manifest.script is not None
        max_retries = int(self.settings.get("quality_control", {}).get("max_scene_retries", 2))

        for scene in manifest.script.scenes:
            self._check_cancelled(manifest)
            if scene.status == "completed" and scene.asset_path and Path(scene.asset_path).exists():
                continue

            est = self.budget.estimate_scene_cost(scene)
            self.budget.ensure_can_spend(
                manifest.budget,
                est,
                include_reserve=False,
                context=f"asset_{scene.scene_id}",
            )

            last_err: Exception | None = None
            for attempt in range(max_retries + 1):
                try:
                    asset_path, observed_cost = self.visual_provider.generate_scene_visual(
                        scene=scene,
                        guide=manifest.script.consistency_guide,
                        assets_dir=assets_dir,
                        aspect_ratio=manifest.request.aspect_ratio,
                    )
                    scene.asset_path = str(asset_path)
                    scene.status = "completed"
                    scene.error_message = None
                    if observed_cost is not None:
                        scene.actual_credits = observed_cost
                        self.budget.record_usage(
                            manifest.budget,
                            stage="assets_generated",
                            item_id=scene.scene_id,
                            model_or_tool=scene.model_tier,
                            credits=observed_cost,
                            is_estimated=False,
                        )
                    else:
                        self.budget.record_usage(
                            manifest.budget,
                            stage="assets_generated",
                            item_id=scene.scene_id,
                            model_or_tool=scene.model_tier,
                            credits=est,
                            is_estimated=True,
                            note="Estimated from configured model tier",
                        )
                    self.store.save_manifest(manifest)
                    last_err = None
                    break
                except (ManualHandoffRequired, QuotaExhaustedError, BudgetExceededError):
                    raise
                except Exception as exc:
                    last_err = exc
                    scene.retry_count += 1
                    scene.error_message = str(exc)
            if last_err is not None:
                scene.status = "failed"
                self.store.save_manifest(manifest)
                raise last_err

    def _stage_narration(self, manifest: ProductionManifest) -> None:
        ep_dir = Path(manifest.project_dir)
        audio_dir = ep_dir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        assert manifest.script is not None
        audio_cfg = self.settings.get("audio", {})
        voice = manifest.channel.narration_voice or audio_cfg.get("kokoro_default_voice", "am_michael")
        # Map descriptive profile voice string to Kokoro voice code if needed
        if "am_" not in voice and "af_" not in voice and "bm_" not in voice and "bf_" not in voice:
            voice = audio_cfg.get("kokoro_default_voice", "am_michael")
        speed = float(audio_cfg.get("kokoro_speed", 0.96))

        for scene in manifest.script.scenes:
            self._check_cancelled(manifest)
            out_wav = audio_dir / f"{scene.scene_id}.wav"
            if scene.audio_path and Path(scene.audio_path).exists() and scene.audio_duration_seconds:
                continue
            path, dur = self.audio_provider.synthesize(
                text=scene.narration_text,
                output_path=out_wav,
                voice=voice,
                speed=speed,
                pronunciation_dict=self.pronunciation_dict,
            )
            scene.audio_path = str(path)
            scene.audio_duration_seconds = round(dur, 2)
            scene.duration_seconds = max(3.5, round(dur + 0.8, 2))
            self.store.save_manifest(manifest)

    def _stage_render_video(self, manifest: ProductionManifest) -> None:
        ep_dir = Path(manifest.project_dir)
        assert manifest.script is not None

        timeline = build_timeline_from_script(
            script=manifest.script,
            channel=manifest.channel,
            resolution=manifest.request.resolution,
            fps=int(self.settings.get("video", {}).get("default_fps", 30)),
        )

        # Render initial unsubtitled pass first or align script SRT deterministically, then run Faster Whisper
        srt_path = ep_dir / "script" / "subtitles.srt"
        narr_map = {s.scene_id: s.narration_text for s in manifest.script.scenes}
        # First render audio-synced video without burned subs so Faster Whisper can transcribe exact audio timings
        raw_video_path = ep_dir / "assets" / "_pre_sub_render.mp4"
        self.editor.render(timeline, raw_video_path, burn_subtitles=False)

        use_whisper = self.settings.get("subtitles", {}).get("engine", "faster_whisper") == "faster_whisper"
        transcript_text = ""
        if use_whisper:
            try:
                _, transcript_text = self.subtitles.generate_from_audio(
                    raw_video_path,
                    srt_path,
                    language=manifest.request.language,
                )
            except Exception as exc:
                logger.warning("Faster Whisper transcription fell back to script alignment: %s", exc)
                _, transcript_text = self.subtitles.generate_from_timeline_script(timeline, narr_map, srt_path)
        else:
            _, transcript_text = self.subtitles.generate_from_timeline_script(timeline, narr_map, srt_path)

        if not srt_path.exists() or not transcript_text.strip():
            _, transcript_text = self.subtitles.generate_from_timeline_script(timeline, narr_map, srt_path)

        timeline.subtitle_srt_path = str(srt_path)
        manifest.timeline = timeline
        (ep_dir / "storyboard" / "timeline.json").write_text(
            timeline.model_dump_json(indent=2), encoding="utf-8"
        )

        final_path = ep_dir / "final_video.mp4"
        self.editor.render(timeline, final_path, burn_subtitles=True)
        manifest.final_video_path = str(final_path)
        self.store.save_manifest(manifest)

    def _stage_quality_inspect(self, manifest: ProductionManifest) -> None:
        ep_dir = Path(manifest.project_dir)
        assert manifest.script is not None and manifest.final_video_path is not None

        final_path = Path(manifest.final_video_path)
        objective = self.qc_inspector.inspect(final_path, manifest.timeline)
        srt_path = ep_dir / "script" / "subtitles.srt"
        transcript_text = srt_path.read_text(encoding="utf-8") if srt_path.exists() else ""

        report = self.creative_provider.inspect_quality(
            video_path=final_path,
            objective_checks=objective,
            script=manifest.script,
            transcript_text=transcript_text,
            episode_dir=ep_dir,
        )
        manifest.quality_report = report
        (ep_dir / "quality_reports" / "quality_report.json").write_text(
            report.model_dump_json(indent=2), encoding="utf-8"
        )
        self.store.save_manifest(manifest)

    def _stage_corrections(self, manifest: ProductionManifest) -> None:
        assert manifest.quality_report is not None and manifest.script is not None
        if manifest.quality_report.passed and not manifest.quality_report.flagged_scenes:
            return

        max_retries = int(self.settings.get("quality_control", {}).get("max_scene_retries", 2))
        needs_rerender = False
        for flag in manifest.quality_report.flagged_scenes:
            scene = next((s for s in manifest.script.scenes if s.scene_id == flag.scene_id), None)
            if not scene or scene.retry_count >= max_retries:
                manifest.quality_report.unresolved_warnings.append(
                    f"{flag.scene_id}: {flag.description} (manual review advised)"
                )
                continue

            if flag.recommended_action == "regenerate_audio":
                scene.audio_path = None
                scene.retry_count += 1
                self._stage_narration(manifest)
                needs_rerender = True
            elif flag.recommended_action == "regenerate_asset":
                est = self.budget.estimate_scene_cost(scene)
                try:
                    self.budget.ensure_can_spend(
                        manifest.budget,
                        est,
                        include_reserve=True,
                        context=f"correction_{scene.scene_id}",
                    )
                    if scene.asset_path and Path(scene.asset_path).exists():
                        Path(scene.asset_path).unlink()
                    scene.asset_path = None
                    scene.status = "pending"
                    scene.retry_count += 1
                    self._stage_assets(manifest)
                    needs_rerender = True
                except BudgetExceededError as exc:
                    manifest.quality_report.unresolved_warnings.append(str(exc))
            elif flag.recommended_action == "re_edit":
                scene.retry_count += 1
                needs_rerender = True
            else:
                manifest.quality_report.unresolved_warnings.append(f"{flag.scene_id}: {flag.description}")

        if needs_rerender:
            self._stage_render_video(manifest)
            self._stage_quality_inspect(manifest)

    def _ensure_packaging_data(self, manifest: ProductionManifest) -> dict[str, Any]:
        ep_dir = Path(manifest.project_dir)
        cache_file = ep_dir / "metadata" / "packaging_raw.json"
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))

        assert manifest.research is not None and manifest.script is not None
        total_dur = manifest.timeline.total_duration_seconds if manifest.timeline else 30.0
        raw = self.creative_provider.generate_packaging(
            request=manifest.request,
            channel=manifest.channel,
            research=manifest.research,
            script=manifest.script,
            total_duration_seconds=total_dur,
            episode_dir=ep_dir,
        )
        cache_file.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
        return raw

    def _stage_shorts(self, manifest: ProductionManifest) -> None:
        ep_dir = Path(manifest.project_dir)
        assert manifest.timeline is not None and manifest.final_video_path is not None
        raw = self._ensure_packaging_data(manifest)

        if not manifest.shorts:
            manifest.shorts = [ShortSpec(**s) for s in raw.get("shorts", [])]
        if not manifest.thumbnails:
            manifest.thumbnails = [ThumbnailVariant(**t) for t in raw.get("thumbnails", [])]
        if not manifest.publishing:
            manifest.publishing = PublishingPackage(**raw.get("publishing", {}))

        shorts_dir = ep_dir / "shorts"
        long_video = Path(manifest.final_video_path)
        rendered_shorts: list[ShortSpec] = []
        for short in manifest.shorts:
            self._check_cancelled(manifest)
            if short.output_video_path and Path(short.output_video_path).exists():
                rendered_shorts.append(short)
                continue
            rendered_shorts.append(
                self.shorts_generator.render_short(
                    short=short,
                    timeline=manifest.timeline,
                    long_form_video=long_video,
                    output_dir=shorts_dir,
                    channel=manifest.channel,
                )
            )
        manifest.shorts = rendered_shorts
        self.store.save_manifest(manifest)

    def _stage_publishing_package(self, manifest: ProductionManifest) -> None:
        ep_dir = Path(manifest.project_dir)
        raw = self._ensure_packaging_data(manifest)
        if not manifest.thumbnails:
            manifest.thumbnails = [ThumbnailVariant(**t) for t in raw.get("thumbnails", [])]
        if not manifest.publishing:
            manifest.publishing = PublishingPackage(**raw.get("publishing", {}))

        thumbs_dir = ep_dir / "thumbnails"
        thumbs_dir.mkdir(parents=True, exist_ok=True)
        for thumb in manifest.thumbnails:
            self._check_cancelled(manifest)
            if thumb.final_image_path and Path(thumb.final_image_path).exists():
                continue
            raw_path = thumbs_dir / f"{thumb.variant_id}_raw.png"
            if not raw_path.exists():
                actual_raw, cost = self.visual_provider.generate_image(
                    prompt=thumb.image_prompt,
                    output_path=raw_path,
                    aspect_ratio="16:9",
                )
                thumb.raw_image_path = str(actual_raw)
                if cost:
                    self.budget.record_usage(
                        manifest.budget,
                        stage="publishing_package_completed",
                        item_id=thumb.variant_id,
                        model_or_tool="image_nano_banana",
                        credits=cost,
                        is_estimated=False,
                    )
            else:
                thumb.raw_image_path = str(raw_path)

            final_jpg = thumbs_dir / f"{thumb.variant_id}.jpg"
            self.thumbnail_composer.compose(
                variant=thumb,
                raw_image_path=Path(thumb.raw_image_path),
                output_path=final_jpg,
                channel=manifest.channel,
            )
            thumb.final_image_path = str(final_jpg)

        if manifest.publishing:
            (ep_dir / "metadata" / "publishing_package.json").write_text(
                manifest.publishing.model_dump_json(indent=2), encoding="utf-8"
            )
        self.store.save_manifest(manifest)

    def _stage_awaiting_approval(self, manifest: ProductionManifest) -> None:
        manifest.run_status = RunStatus.COMPLETED
        self.store.save_manifest(manifest)

    # --- Selective regeneration & human approval controls ---

    def regenerate_scene(self, episode_id: str, scene_id: str) -> ProductionManifest:
        manifest = self.store.load_manifest(episode_id)
        if not manifest or not manifest.script:
            raise KeyError("Episode or script not found.")
        scene = next((s for s in manifest.script.scenes if s.scene_id == scene_id), None)
        if not scene:
            raise KeyError(f"Scene {scene_id} not found.")
        if scene.asset_path and Path(scene.asset_path).exists():
            Path(scene.asset_path).unlink()
        scene.asset_path = None
        scene.status = "pending"
        self.store.invalidate_from_stage(manifest, ProductionStage.ASSETS_GENERATED)
        return self.run_until_approval(episode_id)

    def regenerate_narration(self, episode_id: str) -> ProductionManifest:
        manifest = self.store.load_manifest(episode_id)
        if not manifest or not manifest.script:
            raise KeyError("Episode or script not found.")
        for s in manifest.script.scenes:
            if s.audio_path and Path(s.audio_path).exists():
                Path(s.audio_path).unlink()
            s.audio_path = None
            s.audio_duration_seconds = None
        self.store.invalidate_from_stage(manifest, ProductionStage.NARRATION_COMPLETED)
        return self.run_until_approval(episode_id)

    def regenerate_thumbnails(self, episode_id: str) -> ProductionManifest:
        manifest = self.store.load_manifest(episode_id)
        if not manifest:
            raise KeyError("Episode not found.")
        for t in manifest.thumbnails:
            for p_str in (t.raw_image_path, t.final_image_path):
                if p_str and Path(p_str).exists():
                    Path(p_str).unlink()
            t.raw_image_path = None
            t.final_image_path = None
        self.store.invalidate_from_stage(manifest, ProductionStage.PUBLISHING_PACKAGE_COMPLETED)
        return self.run_until_approval(episode_id)

    def rerender_short(self, episode_id: str, short_id: str) -> ProductionManifest:
        manifest = self.store.load_manifest(episode_id)
        if not manifest:
            raise KeyError("Episode not found.")
        for sh in manifest.shorts:
            if sh.short_id == short_id and sh.output_video_path and Path(sh.output_video_path).exists():
                Path(sh.output_video_path).unlink()
                sh.output_video_path = None
        self.store.invalidate_from_stage(manifest, ProductionStage.SHORTS_GENERATED)
        return self.run_until_approval(episode_id)

    def approve_episode(self, episode_id: str, notes: str = "") -> ProductionManifest:
        manifest = self.store.load_manifest(episode_id)
        if not manifest:
            raise KeyError("Episode not found.")
        manifest.approval_notes = notes
        manifest.approved_at = utc_now_iso()
        self.store.mark_stage_completed(manifest, ProductionStage.APPROVED, note=notes or "Approved by user")
        return manifest

    def export_approved_episode(self, episode_id: str) -> ProductionManifest:
        manifest = self.store.load_manifest(episode_id)
        if not manifest:
            raise KeyError("Episode not found.")
        if ProductionStage.APPROVED not in manifest.completed_stages:
            raise PermissionError("Cannot export/publish before explicit human approval.")
        self.exporter.export_package(manifest)
        self.store.mark_stage_completed(
            manifest,
            ProductionStage.PUBLISHED_OR_EXPORTED,
            note=f"Exported to {manifest.exported_package_path}",
        )
        return manifest
