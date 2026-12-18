from __future__ import annotations

from pathlib import Path

import pytest

from core.budget_manager import BudgetExceededError, BudgetManager
from core.models import ChannelProfile, ProductionRequest, ProductionStage, RunStatus, SceneSpec
from core.state_manager import StateStore


def _sample_channel() -> ChannelProfile:
    return ChannelProfile(
        channel_id="test_ch",
        name="Test Channel",
        description="Channel for testing",
        target_audience="Global English",
    )


def test_state_store_persistence_and_invalidation(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "studio.db", tmp_path / "projects")
    req = ProductionRequest(topic="Nachiketa and the Katha Upanishad", channel_id="test_ch", max_budget_credits=100)
    manifest = store.create_episode(req, _sample_channel())

    assert Path(manifest.project_dir, "production_manifest.json").exists()
    assert manifest.budget.reserved_for_corrections == 20

    store.mark_stage_completed(manifest, ProductionStage.RESEARCH_COMPLETED, "Done")
    store.mark_stage_completed(manifest, ProductionStage.SCRIPT_GENERATED, "Done")

    reloaded = store.load_manifest(manifest.episode_id)
    assert reloaded is not None
    assert ProductionStage.SCRIPT_GENERATED in reloaded.completed_stages

    store.invalidate_from_stage(reloaded, ProductionStage.SCRIPT_GENERATED)
    assert ProductionStage.SCRIPT_GENERATED not in reloaded.completed_stages
    assert ProductionStage.RESEARCH_COMPLETED in reloaded.completed_stages

    store.request_cancel(manifest.episode_id)
    assert store.is_cancelled(manifest.episode_id) is True


def test_budget_manager_optimizes_scene_mix_and_blocks_overrun() -> None:
    bm = BudgetManager({"correction_reserve_ratio": 0.2})
    store_req = ProductionRequest(topic="Test", max_budget_credits=100)
    from core.models import BudgetSnapshot

    snap = BudgetSnapshot(max_budget_credits=100, reserved_for_corrections=20, remaining_budget=100)
    scenes = [
        SceneSpec(
            scene_id=f"s{i}",
            sequence_number=i,
            title=f"Scene {i}",
            narrative_purpose="p",
            emotional_beat="b",
            narration_text="text",
            asset_type="animated_video",
            model_tier="video_clip_veo_fast",
            visual_prompt="prompt",
        )
        for i in range(1, 7)
    ]

    # 6 video clips @ 20 = 120 > 80 usable (100 - 20 reserve). Optimizer must downgrade non-priority clips.
    optimized, planned = bm.optimize_scene_mix(scenes, snap)
    assert planned <= 80
    assert any(s.asset_type == "animated_still" for s in optimized)

    with pytest.raises(BudgetExceededError):
        bm.ensure_can_spend(snap, 95, include_reserve=False, context="test_overrun")

    # Reserve is accessible during bounded corrections
    bm.ensure_can_spend(snap, 95, include_reserve=True, context="test_correction")
