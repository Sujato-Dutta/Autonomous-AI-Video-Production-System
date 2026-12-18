from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProductionStage(str, Enum):
    BRIEF_RECEIVED = "brief_received"
    RESEARCH_COMPLETED = "research_completed"
    SCRIPT_GENERATED = "script_generated"
    VERIFICATION_COMPLETED = "verification_completed"
    STORYBOARD_FINALIZED = "storyboard_finalized"
    ASSETS_GENERATED = "assets_generated"
    NARRATION_COMPLETED = "narration_completed"
    VIDEO_RENDERED = "video_rendered"
    QUALITY_INSPECTED = "quality_inspected"
    CORRECTIONS_COMPLETED = "corrections_completed"
    SHORTS_GENERATED = "shorts_generated"
    PUBLISHING_PACKAGE_COMPLETED = "publishing_package_completed"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    PUBLISHED_OR_EXPORTED = "published_or_exported"


STAGE_ORDER: list[ProductionStage] = list(ProductionStage)


class RunStatus(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED_QUOTA = "paused_quota"
    PAUSED_HANDOFF = "paused_handoff"
    CANCELLED = "cancelled"
    FAILED = "failed"
    COMPLETED = "completed"


class ChannelProfile(BaseModel):
    channel_id: str
    name: str
    description: str
    target_audience: str
    geography: list[str] = Field(default_factory=list)
    content_pillars: list[str] = Field(default_factory=list)
    preferred_language: str = "en"
    narration_voice: str = "am_michael"
    narration_style: str = "Contemplative, cinematic documentary"
    visual_identity: str = ""
    visual_style: str = "Cinematic fantasy"
    storytelling_style: str = ""
    thumbnail_conventions: list[str] = Field(default_factory=list)
    brand_colors: dict[str, str] = Field(default_factory=dict)
    brand_fonts: dict[str, str] = Field(default_factory=dict)
    preferred_episode_duration_minutes: float = 10.0
    publishing_frequency: str = "Weekly"
    competitor_channels: list[str] = Field(default_factory=list)
    editorial_restrictions: list[str] = Field(default_factory=list)
    previous_content_history: list[dict[str, Any]] = Field(default_factory=list)


class ProductionRequest(BaseModel):
    topic: str
    additional_info: str = ""
    reference_links: list[str] = Field(default_factory=list)
    reference_files: list[str] = Field(default_factory=list)
    channel_id: str = "transcendent_minds"
    target_duration_minutes: float = 10.0
    language: str = "en"
    visual_style: str = "Cinematic fantasy"
    narration_style: str = "Contemplative, cinematic documentary"
    max_budget_credits: int = 200
    num_shorts: int = 3
    aspect_ratio: str = "16:9"
    resolution: str = "1920x1080"
    is_trailer_pilot: bool = False


class ResearchSource(BaseModel):
    title: str
    url: str = ""
    source_type: Literal["primary", "secondary", "reference"] = "secondary"
    reliability_note: str = ""
    is_observed: bool = True


class CompetitorInsight(BaseModel):
    channel_name: str
    video_title: str
    url: str = ""
    observed_views: str | None = None
    title_pattern: str = ""
    thumbnail_pattern: str = ""
    is_observed: bool = True


class ResearchClaim(BaseModel):
    claim: str
    evidence: str
    source_urls: list[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "inferred"] = "medium"


class ResearchReport(BaseModel):
    topic: str
    summary: str
    sources: list[ResearchSource] = Field(default_factory=list)
    competitor_videos: list[CompetitorInsight] = Field(default_factory=list)
    key_claims: list[ResearchClaim] = Field(default_factory=list)
    common_misconceptions: list[str] = Field(default_factory=list)
    underexplored_perspectives: list[str] = Field(default_factory=list)
    target_audience_analysis: str = ""
    narrative_opportunities: list[str] = Field(default_factory=list)
    recommended_creative_directions: list[str] = Field(default_factory=list)
    provider_mode: str = "gemini_browser_or_handoff"
    generated_at: str = Field(default_factory=utc_now_iso)


class VerificationItem(BaseModel):
    statement: str
    category: Literal[
        "authentic_scripture",
        "traditional_interpretation",
        "historical_uncertainty",
        "dramatic_interpretation",
        "established_evidence",
        "speculation",
        "copyright_originality",
    ]
    verdict: Literal["verified", "revised", "removed", "needs_review"]
    notes: str = ""
    source_urls: list[str] = Field(default_factory=list)


class VerificationReport(BaseModel):
    overall_passed: bool = True
    checks: list[VerificationItem] = Field(default_factory=list)
    copyright_risks: list[str] = Field(default_factory=list)
    originality_assessment: str = ""
    revisions_applied: list[str] = Field(default_factory=list)
    verified_at: str = Field(default_factory=utc_now_iso)


class VisualConsistencyGuide(BaseModel):
    art_direction: str
    color_palette: list[str] = Field(default_factory=list)
    lighting_style: str = ""
    characters: dict[str, str] = Field(default_factory=dict)
    environments: dict[str, str] = Field(default_factory=dict)
    costumes_and_props: dict[str, str] = Field(default_factory=dict)
    camera_language: str = ""


class SceneSpec(BaseModel):
    scene_id: str
    sequence_number: int
    title: str
    narrative_purpose: str
    emotional_beat: str
    narration_text: str
    dialogue_lines: list[dict[str, str]] = Field(default_factory=list)
    duration_seconds: float = 8.0
    asset_type: Literal["animated_video", "animated_still"] = "animated_still"
    model_tier: str = "image_nano_banana"
    visual_prompt: str
    motion_prompt: str = ""
    camera_movement: Literal[
        "zoom_in", "zoom_out", "pan_left", "pan_right", "dolly_in", "static"
    ] = "zoom_in"
    sound_design: str = ""
    musical_direction: str = ""
    transition_in: str = "fade"
    transition_out: str = "crossfade"
    reference_asset_ids: list[str] = Field(default_factory=list)
    status: Literal["pending", "completed", "failed", "needs_handoff"] = "pending"
    asset_path: str | None = None
    audio_path: str | None = None
    audio_duration_seconds: float | None = None
    retry_count: int = 0
    error_message: str | None = None
    estimated_credits: int = 0
    actual_credits: int | None = None


class ScriptPackage(BaseModel):
    title_working: str
    narrative_angle: str
    opening_hook: str
    emotional_progression: list[str] = Field(default_factory=list)
    full_narration_script: str
    consistency_guide: VisualConsistencyGuide
    scenes: list[SceneSpec] = Field(default_factory=list)
    closing_reflection: str = ""
    generated_at: str = Field(default_factory=utc_now_iso)


class TimelineSegment(BaseModel):
    scene_id: str
    media_path: str
    audio_path: str | None = None
    is_still_image: bool = True
    start_seconds: float
    duration_seconds: float
    camera_movement: str = "zoom_in"
    transition_in: str = "fade"
    transition_out: str = "crossfade"
    transition_duration_s: float = 0.6
    color_grade_preset: str = "cinematic_warm"


class Timeline(BaseModel):
    resolution: str = "1920x1080"
    fps: int = 30
    segments: list[TimelineSegment] = Field(default_factory=list)
    music_bed_path: str | None = None
    music_license_note: str = ""
    subtitle_srt_path: str | None = None
    total_duration_seconds: float = 0.0
    intro_title: str = ""
    outro_text: str = ""


class SceneFlag(BaseModel):
    scene_id: str
    severity: Literal["critical", "warning", "info"] = "warning"
    category: str
    description: str
    recommended_action: Literal["re_edit", "regenerate_asset", "regenerate_audio", "manual_review"] = "re_edit"


class QualityReport(BaseModel):
    passed: bool = False
    objective_checks: dict[str, Any] = Field(default_factory=dict)
    multimodal_scores: dict[str, Any] = Field(default_factory=dict)
    flagged_scenes: list[SceneFlag] = Field(default_factory=list)
    unresolved_warnings: list[str] = Field(default_factory=list)
    inspected_at: str = Field(default_factory=utc_now_iso)


class ThumbnailVariant(BaseModel):
    variant_id: str
    concept_name: str
    image_prompt: str
    overlay_text: str
    raw_image_path: str | None = None
    final_image_path: str | None = None
    rationale: str = ""


class ShortSpec(BaseModel):
    short_id: str
    title: str
    standalone_hook: str
    narrative_summary: str
    source_scene_ids: list[str] = Field(default_factory=list)
    start_seconds: float = 0.0
    duration_seconds: float = 35.0
    caption_lines: list[str] = Field(default_factory=list)
    connection_to_long_form: str = ""
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    output_video_path: str | None = None
    platform_exports: dict[str, str] = Field(default_factory=dict)


class PublishingPackage(BaseModel):
    five_titles: list[str] = Field(default_factory=list)
    recommended_title: str = ""
    recommended_thumbnail_id: str = ""
    title_thumbnail_rationale: str = ""
    description: str = ""
    chapters: list[dict[str, str]] = Field(default_factory=list)
    source_references: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    search_keywords: list[str] = Field(default_factory=list)
    pinned_comment: str = ""
    suggested_publishing_sequence: list[str] = Field(default_factory=list)
    content_series_opportunities: list[str] = Field(default_factory=list)
    follow_up_video_ideas: list[str] = Field(default_factory=list)
    disclosure_note: str = (
        "Includes AI-generated visuals/narration where applicable; set YouTube altered/synthetic content flag accordingly."
    )


class CreditLedgerEntry(BaseModel):
    timestamp: str = Field(default_factory=utc_now_iso)
    stage: str
    item_id: str
    model_or_tool: str
    credits: int
    is_estimated: bool = True
    note: str = ""


class BudgetSnapshot(BaseModel):
    max_budget_credits: int
    reserved_for_corrections: int
    available_account_credits: int | None = None
    estimated_consumed: int = 0
    observed_consumed: int = 0
    remaining_budget: int = 0
    ledger: list[CreditLedgerEntry] = Field(default_factory=list)


class AnalyticsRecord(BaseModel):
    record_id: str
    channel_id: str
    episode_id: str
    title: str
    published_at: str = Field(default_factory=utc_now_iso)
    impressions: int | None = None
    ctr_percent: float | None = None
    views: int | None = None
    watch_time_hours: float | None = None
    avg_view_duration_seconds: float | None = None
    retention_percent: float | None = None
    subscribers_gained: int | None = None
    traffic_sources: dict[str, float] = Field(default_factory=dict)
    audience_geography: dict[str, float] = Field(default_factory=dict)
    revenue_inr: float | None = None
    notes: str = ""
    source: Literal["manual_import", "csv_export", "youtube_studio_observed"] = "manual_import"


class ProductionManifest(BaseModel):
    episode_id: str
    slug: str
    project_dir: str
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    current_stage: ProductionStage = ProductionStage.BRIEF_RECEIVED
    run_status: RunStatus = RunStatus.IDLE
    completed_stages: list[ProductionStage] = Field(default_factory=list)
    stage_errors: dict[str, str] = Field(default_factory=dict)
    pending_handoffs: list[dict[str, Any]] = Field(default_factory=list)
    request: ProductionRequest
    channel: ChannelProfile
    research: ResearchReport | None = None
    script: ScriptPackage | None = None
    verification: VerificationReport | None = None
    timeline: Timeline | None = None
    quality_report: QualityReport | None = None
    thumbnails: list[ThumbnailVariant] = Field(default_factory=list)
    shorts: list[ShortSpec] = Field(default_factory=list)
    publishing: PublishingPackage | None = None
    budget: BudgetSnapshot
    final_video_path: str | None = None
    approval_notes: str = ""
    approved_at: str | None = None
    exported_package_path: str | None = None
