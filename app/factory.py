from __future__ import annotations

from pathlib import Path
from typing import Any

from core.budget_manager import BudgetManager
from core.config import load_settings
from core.orchestrator import ProductionOrchestrator
from core.state_manager import StateStore
from providers.audio import LocalTTSProvider, MockAudioProvider
from providers.gemini import GeminiBrowserOrHandoffProvider, MockGeminiProvider
from providers.google_flow import GoogleFlowOrHandoffProvider, MockVisualProvider


def build_orchestrator(
    mode: str = "live",  # live | mock
    audio_mode: str = "local",  # local | mock
    gemini_mode: str = "auto",  # auto | cdp | manual_handoff
    settings_path: Path | None = None,
) -> tuple[ProductionOrchestrator, dict[str, Any], StateStore]:
    settings = load_settings(settings_path)
    paths = settings["paths"]
    store = StateStore(db_path=paths["db_path"], projects_dir=paths["projects_dir"])
    budget = BudgetManager(settings.get("budget"))

    if mode == "mock":
        research_p = MockGeminiProvider()
        creative_p = research_p
        visual_p = MockVisualProvider()
    else:
        browser_cfg = settings.get("browser", {})
        research_p = GeminiBrowserOrHandoffProvider(
            cdp_url=browser_cfg.get("chrome_cdp_url", "http://127.0.0.1:9222"),
            gemini_url=browser_cfg.get("gemini_url", "https://gemini.google.com/app"),
            mode=gemini_mode,
        )
        creative_p = research_p
        visual_p = GoogleFlowOrHandoffProvider(
            flow_url=browser_cfg.get("google_flow_url", "https://labs.google/fx/tools/flow")
        )

    if audio_mode == "mock":
        audio_p = MockAudioProvider()
    else:
        audio_cfg = settings.get("audio", {})
        audio_p = LocalTTSProvider(
            model_dir=audio_cfg.get("kokoro_model_dir", ".cache/kokoro"),
            default_voice=audio_cfg.get("kokoro_default_voice", "am_michael"),
            default_speed=float(audio_cfg.get("kokoro_speed", 0.96)),
            auto_download=True,
        )

    orch = ProductionOrchestrator(
        store=store,
        budget_manager=budget,
        research_provider=research_p,
        creative_provider=creative_p,
        visual_provider=visual_p,
        audio_provider=audio_p,
        settings=settings,
    )
    return orch, settings, store
