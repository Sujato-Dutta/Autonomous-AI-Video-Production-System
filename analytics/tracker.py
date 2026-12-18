from __future__ import annotations

import csv
import io
import uuid

from core.models import AnalyticsRecord, ChannelProfile
from core.state_manager import StateStore
from providers.base import CreativeIntelligenceProvider


def _opt_int(val: str | None) -> int | None:
    if val is None or not str(val).strip():
        return None
    try:
        return int(float(str(val).replace(",", "").strip()))
    except ValueError:
        return None


def _opt_float(val: str | None) -> float | None:
    if val is None or not str(val).strip():
        return None
    try:
        return float(str(val).replace("%", "").replace(",", "").strip())
    except ValueError:
        return None


class AnalyticsEngine:
    """Stores YouTube Studio metrics (manual or CSV export) and produces creative feedback."""

    def __init__(self, store: StateStore) -> None:
        self.store = store

    def add_record(self, record: AnalyticsRecord) -> AnalyticsRecord:
        self.store.save_analytics_record(record)
        return record

    def import_csv_text(self, csv_text: str, channel_id: str, default_episode_id: str = "imported") -> int:
        reader = csv.DictReader(io.StringIO(csv_text))
        count = 0
        for row in reader:
            norm = {k.strip().lower(): v for k, v in row.items() if k}
            title = norm.get("video title") or norm.get("title") or "Imported Video"
            record = AnalyticsRecord(
                record_id=uuid.uuid4().hex[:10],
                channel_id=channel_id,
                episode_id=norm.get("episode_id") or default_episode_id,
                title=title,
                impressions=_opt_int(norm.get("impressions")),
                ctr_percent=_opt_float(norm.get("impressions click-through rate (%)") or norm.get("ctr")),
                views=_opt_int(norm.get("views")),
                watch_time_hours=_opt_float(norm.get("watch time (hours)")),
                avg_view_duration_seconds=_opt_float(norm.get("average view duration (s)") or norm.get("avg_view_duration")),
                retention_percent=_opt_float(norm.get("retention (%)") or norm.get("retention")),
                subscribers_gained=_opt_int(norm.get("subscribers")),
                revenue_inr=_opt_float(norm.get("estimated revenue (inr)") or norm.get("revenue")),
                source="csv_export",
            )
            self.store.save_analytics_record(record)
            count += 1
        return count

    def summarize_learnings(
        self,
        channel: ChannelProfile,
        creative_provider: CreativeIntelligenceProvider,
    ) -> str:
        records = self.store.list_analytics(channel.channel_id)
        if not records:
            return ""
        return creative_provider.analyze_analytics(channel, records)
