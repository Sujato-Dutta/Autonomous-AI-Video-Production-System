from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.factory import build_orchestrator
from core.config import load_channel_profiles
from core.models import ProductionRequest, ProductionStage


def main() -> int:
    parser = argparse.ArgumentParser(description="Content Production Studio CLI")
    parser.add_argument("--topic", required=True, help="Video topic")
    parser.add_argument("--channel", default="transcendent_minds", help="Channel ID")
    parser.add_argument("--mode", choices=["live", "mock"], default="mock")
    parser.add_argument("--audio", choices=["local", "mock"], default="local")
    parser.add_argument("--trailer", action="store_true", help="3-scene trailer pilot mode")
    parser.add_argument("--budget", type=int, default=200, help="Max generation credits")
    parser.add_argument("--shorts", type=int, default=3, help="Number of Shorts")
    parser.add_argument("--approve-and-export", action="store_true", help="Approve and export after run")
    args = parser.parse_args()

    channels = load_channel_profiles()
    if args.channel not in channels:
        print(f"Unknown channel: {args.channel}", file=sys.stderr)
        return 2
    ch = channels[args.channel]

    orch, _, _ = build_orchestrator(mode=args.mode, audio_mode=args.audio)
    req = ProductionRequest(
        topic=args.topic,
        channel_id=ch.channel_id,
        target_duration_minutes=1.0 if args.trailer else ch.preferred_episode_duration_minutes,
        language=ch.preferred_language,
        visual_style=ch.visual_style,
        narration_style=ch.narration_style,
        max_budget_credits=args.budget,
        num_shorts=args.shorts,
        is_trailer_pilot=args.trailer,
    )
    manifest = orch.create_production(req, ch)
    manifest = orch.run_until_approval(manifest.episode_id)
    print(f"Episode: {manifest.episode_id} | Stage: {manifest.current_stage.value} | Status: {manifest.run_status.value}")

    if args.approve_and_export and ProductionStage.AWAITING_APPROVAL in manifest.completed_stages:
        orch.approve_episode(manifest.episode_id, "CLI auto-approved")
        manifest = orch.export_approved_episode(manifest.episode_id)
        print(f"Exported package: {manifest.exported_package_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
