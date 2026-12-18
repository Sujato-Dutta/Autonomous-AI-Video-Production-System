from __future__ import annotations

import json
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from core.models import (
    AnalyticsRecord,
    BudgetSnapshot,
    ChannelProfile,
    ProductionManifest,
    ProductionRequest,
    ProductionStage,
    RunStatus,
    STAGE_ORDER,
    utc_now_iso,
)


EPISODE_SUBDIRS = (
    "research",
    "script",
    "storyboard",
    "assets",
    "audio",
    "thumbnails",
    "shorts",
    "metadata",
    "quality_reports",
    "export",
)


def slugify(text: str, max_len: int = 48) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return (cleaned[:max_len].strip("-")) or "episode"


class StateStore:
    """SQLite + filesystem manifest store for resumable episode productions."""

    def __init__(self, db_path: str | Path, projects_dir: str | Path) -> None:
        self.db_path = Path(db_path)
        self.projects_dir = Path(projects_dir)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS episodes (
                    episode_id TEXT PRIMARY KEY,
                    slug TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    channel_id TEXT NOT NULL,
                    project_dir TEXT NOT NULL,
                    current_stage TEXT NOT NULL,
                    run_status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    manifest_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS stage_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    episode_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    status TEXT NOT NULL,
                    message TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS analytics_records (
                    record_id TEXT PRIMARY KEY,
                    channel_id TEXT NOT NULL,
                    episode_id TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                """
            )

    def create_episode(
        self,
        request: ProductionRequest,
        channel: ChannelProfile,
        correction_reserve_ratio: float = 0.20,
    ) -> ProductionManifest:
        episode_id = uuid.uuid4().hex[:10]
        slug = f"{slugify(request.topic)}-{episode_id[:6]}"
        project_dir = (self.projects_dir / slug).resolve()
        for sub in EPISODE_SUBDIRS:
            (project_dir / sub).mkdir(parents=True, exist_ok=True)

        reserved = int(round(request.max_budget_credits * correction_reserve_ratio))
        budget = BudgetSnapshot(
            max_budget_credits=request.max_budget_credits,
            reserved_for_corrections=reserved,
            remaining_budget=request.max_budget_credits,
        )

        manifest = ProductionManifest(
            episode_id=episode_id,
            slug=slug,
            project_dir=str(project_dir),
            current_stage=ProductionStage.BRIEF_RECEIVED,
            run_status=RunStatus.IDLE,
            completed_stages=[ProductionStage.BRIEF_RECEIVED],
            request=request,
            channel=channel,
            budget=budget,
        )
        self.save_manifest(manifest)
        self.log_event(episode_id, ProductionStage.BRIEF_RECEIVED.value, "completed", "Brief received")
        return manifest

    def save_manifest(self, manifest: ProductionManifest) -> None:
        manifest.updated_at = utc_now_iso()
        project_dir = Path(manifest.project_dir)
        project_dir.mkdir(parents=True, exist_ok=True)
        for sub in EPISODE_SUBDIRS:
            (project_dir / sub).mkdir(parents=True, exist_ok=True)

        manifest_path = project_dir / "production_manifest.json"
        serialized = manifest.model_dump_json(indent=2)
        manifest_path.write_text(serialized, encoding="utf-8")

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO episodes (
                    episode_id, slug, topic, channel_id, project_dir,
                    current_stage, run_status, created_at, updated_at, manifest_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(episode_id) DO UPDATE SET
                    topic = excluded.topic,
                    channel_id = excluded.channel_id,
                    current_stage = excluded.current_stage,
                    run_status = excluded.run_status,
                    updated_at = excluded.updated_at,
                    manifest_json = excluded.manifest_json
                """,
                (
                    manifest.episode_id,
                    manifest.slug,
                    manifest.request.topic,
                    manifest.channel.channel_id,
                    manifest.project_dir,
                    manifest.current_stage.value,
                    manifest.run_status.value,
                    manifest.created_at,
                    manifest.updated_at,
                    serialized,
                ),
            )

    def load_manifest(self, episode_id: str) -> ProductionManifest | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT manifest_json FROM episodes WHERE episode_id = ?",
                (episode_id,),
            ).fetchone()
        if not row:
            return None
        return ProductionManifest.model_validate_json(row["manifest_json"])

    def list_episodes(self, channel_id: str | None = None) -> list[dict[str, Any]]:
        query = (
            "SELECT episode_id, slug, topic, channel_id, project_dir, current_stage, "
            "run_status, created_at, updated_at FROM episodes"
        )
        params: tuple[Any, ...] = ()
        if channel_id:
            query += " WHERE channel_id = ?"
            params = (channel_id,)
        query += " ORDER BY updated_at DESC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def log_event(self, episode_id: str, stage: str, status: str, message: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO stage_events (episode_id, stage, status, message, created_at) VALUES (?, ?, ?, ?, ?)",
                (episode_id, stage, status, message, utc_now_iso()),
            )

    def get_events(self, episode_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT stage, status, message, created_at FROM stage_events WHERE episode_id = ? ORDER BY id DESC LIMIT ?",
                (episode_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_stage_completed(self, manifest: ProductionManifest, stage: ProductionStage, note: str = "") -> None:
        if stage not in manifest.completed_stages:
            manifest.completed_stages.append(stage)
        manifest.current_stage = stage
        manifest.stage_errors.pop(stage.value, None)
        self.save_manifest(manifest)
        self.log_event(manifest.episode_id, stage.value, "completed", note)

    def invalidate_from_stage(self, manifest: ProductionManifest, stage: ProductionStage) -> None:
        """Invalidate a stage and all downstream stages for selective regeneration."""
        idx = STAGE_ORDER.index(stage)
        to_remove = set(STAGE_ORDER[idx:])
        manifest.completed_stages = [s for s in manifest.completed_stages if s not in to_remove]
        if idx > 0:
            manifest.current_stage = STAGE_ORDER[idx - 1]
        else:
            manifest.current_stage = ProductionStage.BRIEF_RECEIVED
        manifest.run_status = RunStatus.IDLE
        self.save_manifest(manifest)
        self.log_event(manifest.episode_id, stage.value, "invalidated", f"Selective rerun from {stage.value}")

    def request_cancel(self, episode_id: str) -> None:
        manifest = self.load_manifest(episode_id)
        if manifest:
            manifest.run_status = RunStatus.CANCELLED
            self.save_manifest(manifest)
            self.log_event(episode_id, manifest.current_stage.value, "cancelled", "Cancellation requested by user")

    def is_cancelled(self, episode_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT run_status FROM episodes WHERE episode_id = ?",
                (episode_id,),
            ).fetchone()
        return bool(row and row["run_status"] == RunStatus.CANCELLED.value)

    def save_analytics_record(self, record: AnalyticsRecord) -> None:
        payload = record.model_dump_json()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO analytics_records (record_id, channel_id, episode_id, published_at, payload_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(record_id) DO UPDATE SET
                    payload_json = excluded.payload_json
                """,
                (record.record_id, record.channel_id, record.episode_id, record.published_at, payload),
            )

    def list_analytics(self, channel_id: str | None = None) -> list[AnalyticsRecord]:
        query = "SELECT payload_json FROM analytics_records"
        params: tuple[Any, ...] = ()
        if channel_id:
            query += " WHERE channel_id = ?"
            params = (channel_id,)
        query += " ORDER BY published_at DESC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [AnalyticsRecord.model_validate_json(r["payload_json"]) for r in rows]
