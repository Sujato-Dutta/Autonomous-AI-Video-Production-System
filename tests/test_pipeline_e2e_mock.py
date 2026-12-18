from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from core.budget_manager import BudgetManager
from core.config import load_channel_profiles, load_settings
from core.models import ProductionRequest, ProductionStage, RunStatus
from core.orchestrator import ProductionOrchestrator
from core.state_manager import StateStore
from production.editing.ffmpeg_editor import probe_media
from providers.audio import MockAudioProvider
from providers.gemini import GeminiBrowserOrHandoffProvider, MockGeminiProvider
from providers.google_flow import MockVisualProvider


def _build_test_settings(tmp_path: Path) -> dict:
    settings = load_settings()
    settings["paths"]["projects_dir"] = str(tmp_path / "projects")
    settings["paths"]["db_path"] = str(tmp_path / "studio.db")
    settings["paths"]["cache_dir"] = str(tmp_path / ".cache")
    settings["video"]["default_resolution"] = "1280x720"
    # Use deterministic alignment in unit tests so Whisper model download isn't required offline
    settings["subtitles"]["engine"] = "transcript_align"
    return settings


def test_full_e2e_mock_pipeline_with_real_ffmpeg_and_qc(tmp_path: Path) -> None:
    """
    Uses MockGeminiProvider + MockVisualProvider + MockAudioProvider paired with
    REAL FFmpeg video rendering, Pillow thumbnail composition, 9:16 Shorts rendering,
    real ObjectiveQualityInspector (FFprobe/FFmpeg), SQLite state persistence, and approval gating.
    """
    settings = _build_test_settings(tmp_path)
    store = StateStore(settings["paths"]["db_path"], settings["paths"]["projects_dir"])
    budget = BudgetManager(settings["budget"])
    gemini = MockGeminiProvider()
    visual = MockVisualProvider()
    audio = MockAudioProvider()

    orch = ProductionOrchestrator(
        store=store,
        budget_manager=budget,
        research_provider=gemini,
        creative_provider=gemini,
        visual_provider=visual,
        audio_provider=audio,
        settings=settings,
    )

    channels = load_channel_profiles()
    ch = channels["transcendent_minds"]
    req = ProductionRequest(
        topic="The Boy Who Asked Death Its Greatest Secret — Nachiketa and the Katha Upanishad",
        channel_id=ch.channel_id,
        max_budget_credits=200,
        num_shorts=2,
        resolution="1280x720",
        is_trailer_pilot=True,
    )

    manifest = orch.create_production(req, ch)
    manifest = orch.run_until_approval(manifest.episode_id)

    assert manifest.run_status == RunStatus.COMPLETED
    assert ProductionStage.AWAITING_APPROVAL in manifest.completed_stages
    assert manifest.final_video_path and Path(manifest.final_video_path).exists()
    assert manifest.quality_report and manifest.quality_report.passed is True
    assert manifest.quality_report.objective_checks["has_video"] is True
    assert manifest.quality_report.objective_checks["has_audio"] is True

    # Verify 3 thumbnails at 1280x720
    assert len(manifest.thumbnails) == 3
    for t in manifest.thumbnails:
        assert t.final_image_path and Path(t.final_image_path).exists()
        with Image.open(t.final_image_path) as im:
            assert im.size == (1280, 720)

    # Verify 2 Shorts at 1080x1920 via real ffprobe
    assert len(manifest.shorts) == 2
    ffprobe_bin = settings["paths"]["ffprobe_bin"]
    for sh in manifest.shorts:
        assert sh.output_video_path and Path(sh.output_video_path).exists()
        info = probe_media(ffprobe_bin, Path(sh.output_video_path))
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        assert (v["width"], v["height"]) == (1080, 1920)
        assert set(sh.platform_exports.keys()) == {"youtube_shorts", "instagram_reels", "facebook_reels"}

    # Cannot export before explicit human approval
    with pytest.raises(PermissionError):
        orch.export_approved_episode(manifest.episode_id)

    orch.approve_episode(manifest.episode_id, "Looks great")
    exported = orch.export_approved_episode(manifest.episode_id)
    assert ProductionStage.PUBLISHED_OR_EXPORTED in exported.completed_stages
    assert Path(exported.exported_package_path, "youtube_studio_handoff.md").exists()
    assert Path(exported.exported_package_path, "final_video.mp4").exists()


def test_manual_handoff_pause_and_resume(tmp_path: Path) -> None:
    settings = _build_test_settings(tmp_path)
    store = StateStore(settings["paths"]["db_path"], settings["paths"]["projects_dir"])
    budget = BudgetManager(settings["budget"])
    live_handoff = GeminiBrowserOrHandoffProvider(mode="manual_handoff")
    mock_fallback = MockGeminiProvider()

    orch = ProductionOrchestrator(
        store=store,
        budget_manager=budget,
        research_provider=live_handoff,
        creative_provider=live_handoff,
        visual_provider=MockVisualProvider(),
        audio_provider=MockAudioProvider(),
        settings=settings,
    )
    ch = load_channel_profiles()["transcendent_minds"]
    req = ProductionRequest(topic="Nachiketa Test", channel_id=ch.channel_id, is_trailer_pilot=True)
    m = orch.create_production(req, ch)

    # Should pause cleanly at research handoff
    paused = orch.run_until_approval(m.episode_id)
    assert paused.run_status == RunStatus.PAUSED_HANDOFF
    assert len(paused.pending_handoffs) == 1
    assert paused.pending_handoffs[0]["stage"] == "research"
    assert Path(paused.pending_handoffs[0]["prompt_path"]).exists()

    # Supply response JSON and resume -> moves past research and pauses at script
    expected_resp = Path(paused.pending_handoffs[0]["expected_output_path"])
    sample_research = mock_fallback.research(req, ch, Path(paused.project_dir))
    expected_resp.write_text(sample_research.model_dump_json(indent=2), encoding="utf-8")

    paused2 = orch.run_until_approval(m.episode_id)
    assert ProductionStage.RESEARCH_COMPLETED in paused2.completed_stages
    assert paused2.run_status == RunStatus.PAUSED_HANDOFF
    assert paused2.pending_handoffs[0]["stage"] == "script"
