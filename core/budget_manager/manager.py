from __future__ import annotations

from typing import Any

from core.models import BudgetSnapshot, CreditLedgerEntry, SceneSpec


class BudgetExceededError(RuntimeError):
    """Raised when proceeding would exceed the allowed included credit budget."""


class BudgetManager:
    """Tracks estimated and observed credit consumption with zero paid spend."""

    def __init__(self, budget_settings: dict[str, Any] | None = None) -> None:
        cfg = budget_settings or {}
        self.correction_reserve_ratio = float(cfg.get("correction_reserve_ratio", 0.20))
        self.unit_costs: dict[str, int] = {
            "video_clip_veo_fast": 20,
            "video_clip_veo_quality": 100,
            "image_nano_banana": 2,
            "image_imagen": 4,
            "native_audio_clip": 5,
            "gemini_chat_prompt": 0,
            "local_kokoro_tts": 0,
            "local_ffmpeg_ken_burns": 0,
            **{k: int(v) for k, v in (cfg.get("estimated_unit_costs") or {}).items()},
        }

    def estimate_scene_cost(self, scene: SceneSpec) -> int:
        if scene.asset_type == "animated_video":
            return self.unit_costs.get(scene.model_tier, self.unit_costs["video_clip_veo_fast"])
        return self.unit_costs.get(scene.model_tier, self.unit_costs["image_nano_banana"])

    def optimize_scene_mix(
        self,
        scenes: list[SceneSpec],
        snapshot: BudgetSnapshot,
        allow_reserve_usage: bool = False,
    ) -> tuple[list[SceneSpec], int]:
        """
        Optimize animated video vs animated still-image allocation so the storyboard
        fits within available non-reserved credits (or full remaining budget during corrections).
        """
        available = self.effective_available_credits(snapshot, include_reserve=allow_reserve_usage)
        video_cost = self.unit_costs["video_clip_veo_fast"]
        still_cost = self.unit_costs["image_nano_banana"]

        # Already completed scenes keep their existing assets (0 additional cost).
        pending = [s for s in scenes if s.status != "completed"]
        if not pending:
            return scenes, 0

        # Start by keeping requested animated_video scenes; downgrade non-climax scenes if over budget.
        # Priority heuristic: opening (seq 1), midpoint climax, and closing scenes retain video first.
        total_scenes = len(scenes)
        priority_seqs = {1, max(1, total_scenes // 2), total_scenes}

        # Assign initial estimates
        for s in pending:
            if s.asset_type == "animated_video" and s.model_tier not in self.unit_costs:
                s.model_tier = "video_clip_veo_fast"
            elif s.asset_type == "animated_still" and s.model_tier not in self.unit_costs:
                s.model_tier = "image_nano_banana"
            s.estimated_credits = self.estimate_scene_cost(s)

        total_est = sum(s.estimated_credits for s in pending)
        if total_est <= available:
            return scenes, total_est

        # First downgrade video_clip_veo_quality -> video_clip_veo_fast
        for s in pending:
            if total_est <= available:
                break
            if s.asset_type == "animated_video" and s.model_tier == "video_clip_veo_quality":
                s.model_tier = "video_clip_veo_fast"
                s.estimated_credits = self.estimate_scene_cost(s)
                total_est = sum(x.estimated_credits for x in pending)

        # Next downgrade non-priority animated_video -> animated_still (image + FFmpeg Ken Burns)
        for s in pending:
            if total_est <= available:
                break
            if s.asset_type == "animated_video" and s.sequence_number not in priority_seqs:
                s.asset_type = "animated_still"
                s.model_tier = "image_nano_banana"
                s.estimated_credits = self.estimate_scene_cost(s)
                total_est = sum(x.estimated_credits for x in pending)

        # Finally downgrade remaining video scenes if still over budget
        for s in pending:
            if total_est <= available:
                break
            if s.asset_type == "animated_video":
                s.asset_type = "animated_still"
                s.model_tier = "image_nano_banana"
                s.estimated_credits = self.estimate_scene_cost(s)
                total_est = sum(x.estimated_credits for x in pending)

        return scenes, total_est

    def effective_available_credits(
        self, snapshot: BudgetSnapshot, include_reserve: bool = False
    ) -> int:
        used = snapshot.observed_consumed if snapshot.observed_consumed > 0 else snapshot.estimated_consumed
        cap = snapshot.max_budget_credits
        if snapshot.available_account_credits is not None:
            cap = min(cap, used + snapshot.available_account_credits)
        if not include_reserve:
            cap = max(0, cap - snapshot.reserved_for_corrections)
        remaining = max(0, cap - used)
        return remaining

    def ensure_can_spend(
        self,
        snapshot: BudgetSnapshot,
        planned_credits: int,
        include_reserve: bool = False,
        context: str = "",
    ) -> None:
        avail = self.effective_available_credits(snapshot, include_reserve=include_reserve)
        if planned_credits > avail:
            raise BudgetExceededError(
                f"Budget pause ({context}): planned {planned_credits} credits exceeds "
                f"available allowance {avail} (zero paid overages permitted)."
            )

    def record_usage(
        self,
        snapshot: BudgetSnapshot,
        stage: str,
        item_id: str,
        model_or_tool: str,
        credits: int,
        is_estimated: bool = True,
        note: str = "",
    ) -> BudgetSnapshot:
        entry = CreditLedgerEntry(
            stage=stage,
            item_id=item_id,
            model_or_tool=model_or_tool,
            credits=credits,
            is_estimated=is_estimated,
            note=note,
        )
        snapshot.ledger.append(entry)
        if is_estimated:
            snapshot.estimated_consumed += credits
        else:
            snapshot.observed_consumed += credits
        used = max(snapshot.observed_consumed, snapshot.estimated_consumed)
        snapshot.remaining_budget = max(0, snapshot.max_budget_credits - used)
        return snapshot
