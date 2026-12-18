from __future__ import annotations

from pathlib import Path

from analytics.tracker import AnalyticsEngine
from core.config import load_channel_profiles, save_channel_profile
from core.models import ChannelProfile
from core.state_manager import StateStore
from providers.gemini import MockGeminiProvider


def test_multiple_channel_profiles_and_analytics_csv_import(tmp_path: Path) -> None:
    custom = ChannelProfile(
        channel_id="ai_frontiers",
        name="AI Frontiers",
        description="Deep technical documentaries on machine intelligence.",
        target_audience="Engineers and researchers",
        content_pillars=["Artificial Intelligence", "Science and Technology"],
    )
    save_channel_profile(custom, channels_dir=tmp_path)
    loaded = load_channel_profiles(channels_dir=tmp_path)
    assert "ai_frontiers" in loaded

    store = StateStore(tmp_path / "studio.db", tmp_path / "projects")
    analytics = AnalyticsEngine(store)
    csv_sample = (
        "Video Title,Views,Impressions,Impressions click-through rate (%),Retention (%)\n"
        "How Transformers Reason,12400,150000,6.4,48.5\n"
    )
    count = analytics.import_csv_text(csv_sample, channel_id="ai_frontiers")
    assert count == 1

    summary = analytics.summarize_learnings(custom, MockGeminiProvider())
    assert "AI Frontiers" in summary
    assert "1 record(s)" in summary
