from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from core.models import (
    AnalyticsRecord,
    ChannelProfile,
    ProductionRequest,
    QualityReport,
    ResearchReport,
    SceneSpec,
    ScriptPackage,
    Timeline,
    VerificationReport,
    VisualConsistencyGuide,
)


class ManualHandoffRequired(RuntimeError):
    """Raised when automated browser interaction is unavailable or paused for user handoff."""

    def __init__(self, stage: str, prompt_path: Path, instructions: str, expected_output_path: Path) -> None:
        super().__init__(instructions)
        self.stage = stage
        self.prompt_path = prompt_path
        self.instructions = instructions
        self.expected_output_path = expected_output_path


class QuotaExhaustedError(RuntimeError):
    """Raised when included Google account quota/credits are exhausted."""


class ResearchProvider(ABC):
    @abstractmethod
    def research(self, request: ProductionRequest, channel: ChannelProfile, episode_dir: Path) -> ResearchReport:
        ...


class CreativeIntelligenceProvider(ABC):
    @abstractmethod
    def generate_script(
        self,
        request: ProductionRequest,
        channel: ChannelProfile,
        research: ResearchReport,
        performance_learnings: str,
        episode_dir: Path,
    ) -> ScriptPackage:
        ...

    @abstractmethod
    def verify_script(
        self,
        channel: ChannelProfile,
        research: ResearchReport,
        script: ScriptPackage,
        episode_dir: Path,
    ) -> tuple[VerificationReport, ScriptPackage | None]:
        ...

    @abstractmethod
    def generate_packaging(
        self,
        request: ProductionRequest,
        channel: ChannelProfile,
        research: ResearchReport,
        script: ScriptPackage,
        total_duration_seconds: float,
        episode_dir: Path,
    ) -> dict[str, Any]:
        ...

    @abstractmethod
    def inspect_quality(
        self,
        video_path: Path,
        objective_checks: dict[str, Any],
        script: ScriptPackage,
        transcript_text: str,
        episode_dir: Path,
    ) -> QualityReport:
        ...

    @abstractmethod
    def analyze_analytics(
        self,
        channel: ChannelProfile,
        records: list[AnalyticsRecord],
    ) -> str:
        ...


class VisualGenerationProvider(ABC):
    @abstractmethod
    def get_available_credits(self) -> int | None:
        ...

    @abstractmethod
    def generate_scene_visual(
        self,
        scene: SceneSpec,
        guide: VisualConsistencyGuide,
        assets_dir: Path,
        aspect_ratio: str = "16:9",
    ) -> tuple[Path, int | None]:
        """Generate or import visual for scene; return (asset_path, observed_credits_used)."""
        ...

    @abstractmethod
    def generate_image(
        self,
        prompt: str,
        output_path: Path,
        aspect_ratio: str = "16:9",
    ) -> tuple[Path, int | None]:
        ...


class AudioGenerationProvider(ABC):
    @abstractmethod
    def synthesize(
        self,
        text: str,
        output_path: Path,
        voice: str = "am_michael",
        speed: float = 0.96,
        pronunciation_dict: dict[str, str] | None = None,
    ) -> tuple[Path, float]:
        """Synthesize narration to WAV/MP3; return (audio_path, duration_seconds)."""
        ...


class EditingEngine(ABC):
    @abstractmethod
    def render(self, timeline: Timeline, output_path: Path) -> Path:
        ...


class PublishingProvider(ABC):
    @abstractmethod
    def prepare_export(self, manifest_path: Path, export_dir: Path) -> Path:
        ...
