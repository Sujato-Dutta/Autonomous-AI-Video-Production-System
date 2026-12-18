from __future__ import annotations

import json
import logging
import urllib.request
from pathlib import Path
from typing import Any

from core.config import WORKSPACE_ROOT
from core.models import (
    AnalyticsRecord,
    ChannelProfile,
    CompetitorInsight,
    ProductionRequest,
    QualityReport,
    ResearchClaim,
    ResearchReport,
    ResearchSource,
    SceneFlag,
    SceneSpec,
    ScriptPackage,
    VerificationItem,
    VerificationReport,
    VisualConsistencyGuide,
)
from providers.base import (
    CreativeIntelligenceProvider,
    ManualHandoffRequired,
    ResearchProvider,
)
from providers.browser.handoff import HandoffManager, extract_json_payload

logger = logging.getLogger(__name__)


def _load_prompt_template(name: str) -> str:
    path = WORKSPACE_ROOT / "prompts" / f"{name}.txt"
    return path.read_text(encoding="utf-8")


def _cdp_available(cdp_url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{cdp_url.rstrip('/')}/json/version", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


class GeminiBrowserOrHandoffProvider(ResearchProvider, CreativeIntelligenceProvider):
    """
    Interacts with Gemini Chat web UI via Chrome CDP when available,
    with seamless resumable Manual Handoff fallback via handoffs/ files.
    """

    def __init__(
        self,
        cdp_url: str = "http://127.0.0.1:9222",
        gemini_url: str = "https://gemini.google.com/app",
        mode: str = "auto",  # auto | cdp | manual_handoff
        timeout_ms: int = 120000,
    ) -> None:
        self.cdp_url = cdp_url
        self.gemini_url = gemini_url
        self.mode = mode
        self.timeout_ms = timeout_ms

    def _run_prompt_or_handoff(
        self,
        stage_key: str,
        prompt_text: str,
        episode_dir: Path,
        instructions: str,
    ) -> Any:
        handoff = HandoffManager(episode_dir)
        prompt_path = handoff.write_prompt(stage_key, prompt_text)

        # 1. Check if user or Antigravity already placed a valid response
        existing = handoff.read_response_json(stage_key)
        if existing is not None:
            return existing

        # 2. If CDP mode is enabled and Chrome debugging endpoint responds, attempt automated prompt submission
        if self.mode in ("auto", "cdp") and _cdp_available(self.cdp_url):
            try:
                raw_response = self._submit_via_cdp(prompt_text)
                if raw_response:
                    handoff.save_response_text(stage_key, raw_response)
                    return extract_json_payload(raw_response)
            except Exception as exc:
                logger.warning("CDP Gemini submission fell back to manual handoff (%s): %s", stage_key, exc)

        # 3. Pause cleanly with resumable manual handoff
        raise ManualHandoffRequired(
            stage=stage_key,
            prompt_path=prompt_path,
            instructions=instructions,
            expected_output_path=handoff.response_file(stage_key),
        )

    def _submit_via_cdp(self, prompt_text: str) -> str:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(self.cdp_url)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            try:
                page.goto(self.gemini_url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2500)

                # Locate Gemini's rich-text prompt input (contenteditable textbox)
                box = page.locator("div[contenteditable='true'][role='textbox'], rich-textarea div[contenteditable='true']").first
                box.wait_for(state="visible", timeout=20000)
                box.click()
                # Use clipboard/fill safely for multi-line prompts
                page.evaluate(
                    """([el, text]) => {
                        el.focus();
                        document.execCommand('insertText', false, text);
                    }""",
                    [box.element_handle(), prompt_text],
                )
                page.wait_for_timeout(400)
                page.keyboard.press("Enter")

                # Wait for response streaming to complete (stop button disappears & response stabilizes)
                page.wait_for_timeout(4000)
                last_text = ""
                stable_ticks = 0
                max_ticks = max(10, self.timeout_ms // 2000)
                for _ in range(max_ticks):
                    page.wait_for_timeout(2000)
                    responses = page.locator("model-response, .model-response-text, message-content")
                    count = responses.count()
                    if count == 0:
                        continue
                    current = responses.nth(count - 1).inner_text().strip()
                    if current and current == last_text:
                        stable_ticks += 1
                        if stable_ticks >= 3:
                            return current
                    else:
                        last_text = current
                        stable_ticks = 0
                if last_text:
                    return last_text
                raise TimeoutError("Timed out waiting for Gemini Chat response.")
            finally:
                page.close()

    def research(self, request: ProductionRequest, channel: ChannelProfile, episode_dir: Path) -> ResearchReport:
        tmpl = _load_prompt_template("research")
        refs = ", ".join(request.reference_links + request.reference_files) or "None provided"
        prompt = tmpl.format(
            topic=request.topic,
            additional_info=request.additional_info or "None",
            references=refs,
            channel_name=channel.name,
            channel_description=channel.description,
            target_audience=channel.target_audience,
            geography=", ".join(channel.geography),
            content_pillars=", ".join(channel.content_pillars),
            competitor_channels=", ".join(channel.competitor_channels),
            editorial_restrictions="; ".join(channel.editorial_restrictions),
        )
        data = self._run_prompt_or_handoff(
            "research",
            prompt,
            episode_dir,
            "Submit the research prompt in Gemini Chat / Deep Research and paste the JSON response to resume.",
        )
        data.setdefault("provider_mode", "gemini_web")
        return ResearchReport(**data)

    def generate_script(
        self,
        request: ProductionRequest,
        channel: ChannelProfile,
        research: ResearchReport,
        performance_learnings: str,
        episode_dir: Path,
    ) -> ScriptPackage:
        tmpl = _load_prompt_template("creative_director")
        mode_desc = (
            "Short proof-of-concept trailer (3 connected cinematic scenes, ~45-60 seconds total)"
            if request.is_trailer_pilot
            else f"Full episode ({request.target_duration_minutes} minutes)"
        )
        prompt = tmpl.format(
            topic=request.topic,
            production_mode=mode_desc,
            target_duration_minutes=1.0 if request.is_trailer_pilot else request.target_duration_minutes,
            language=request.language,
            visual_style=request.visual_style,
            narration_style=request.narration_style,
            channel_name=channel.name,
            storytelling_style=channel.storytelling_style,
            visual_identity=channel.visual_identity,
            editorial_restrictions="; ".join(channel.editorial_restrictions),
            performance_learnings=performance_learnings or "No prior episode analytics yet.",
            research_json=research.model_dump_json(indent=2),
        )
        data = self._run_prompt_or_handoff(
            "script",
            prompt,
            episode_dir,
            "Submit the creative director prompt in Gemini Chat and paste the JSON ScriptPackage response to resume.",
        )
        return ScriptPackage(**data)

    def verify_script(
        self,
        channel: ChannelProfile,
        research: ResearchReport,
        script: ScriptPackage,
        episode_dir: Path,
    ) -> tuple[VerificationReport, ScriptPackage | None]:
        tmpl = _load_prompt_template("verification")
        prompt = tmpl.format(
            editorial_restrictions="; ".join(channel.editorial_restrictions),
            research_json=research.model_dump_json(indent=2),
            script_json=script.model_dump_json(indent=2),
        )
        data = self._run_prompt_or_handoff(
            "verification",
            prompt,
            episode_dir,
            "Run the independent verification prompt in a fresh Gemini Chat and paste the JSON result to resume.",
        )
        report = VerificationReport(**data["verification_report"])
        revised_raw = data.get("revised_script")
        revised = ScriptPackage(**revised_raw) if revised_raw else None
        return report, revised

    def generate_packaging(
        self,
        request: ProductionRequest,
        channel: ChannelProfile,
        research: ResearchReport,
        script: ScriptPackage,
        total_duration_seconds: float,
        episode_dir: Path,
    ) -> dict[str, Any]:
        tmpl = _load_prompt_template("growth_packaging")
        prompt = tmpl.format(
            channel_name=channel.name,
            thumbnail_conventions="; ".join(channel.thumbnail_conventions),
            brand_colors=json.dumps(channel.brand_colors),
            research_json=research.model_dump_json(indent=2),
            script_json=script.model_dump_json(indent=2),
            total_duration_seconds=round(total_duration_seconds, 1),
            num_shorts=request.num_shorts,
        )
        return self._run_prompt_or_handoff(
            "packaging",
            prompt,
            episode_dir,
            "Run the YouTube growth & packaging prompt in Gemini Chat and paste the JSON response to resume.",
        )

    def inspect_quality(
        self,
        video_path: Path,
        objective_checks: dict[str, Any],
        script: ScriptPackage,
        transcript_text: str,
        episode_dir: Path,
    ) -> QualityReport:
        tmpl = _load_prompt_template("quality_inspection")
        scenes_summary = [
            {
                "scene_id": s.scene_id,
                "title": s.title,
                "narration_text": s.narration_text,
                "asset_type": s.asset_type,
            }
            for s in script.scenes
        ]
        prompt = tmpl.format(
            objective_checks_json=json.dumps(objective_checks, indent=2),
            scenes_summary_json=json.dumps(scenes_summary, indent=2),
            transcript_text=transcript_text or "(No transcript extracted)",
        )
        # Try automated handoff or manual upload of video_path into Gemini
        data = self._run_prompt_or_handoff(
            "quality_inspection",
            prompt,
            episode_dir,
            f"Upload {video_path.name} (or key frames) to Gemini Chat with the QC prompt and paste the JSON report.",
        )
        return QualityReport(
            passed=bool(data.get("passed", True)) and bool(objective_checks.get("passed", True)),
            objective_checks=objective_checks,
            multimodal_scores=data.get("multimodal_scores", {}),
            flagged_scenes=[SceneFlag(**f) for f in data.get("flagged_scenes", [])],
            unresolved_warnings=data.get("unresolved_warnings", []),
        )

    def analyze_analytics(
        self,
        channel: ChannelProfile,
        records: list[AnalyticsRecord],
    ) -> str:
        if not records:
            return "No published analytics records available yet."
        avg_ctr = [r.ctr_percent for r in records if r.ctr_percent is not None]
        avg_ret = [r.retention_percent for r in records if r.retention_percent is not None]
        summary_lines = [
            f"Observed records for {channel.name}: {len(records)} episode(s).",
            f"Average observed CTR: {sum(avg_ctr)/len(avg_ctr):.2f}%" if avg_ctr else "CTR not yet recorded.",
            f"Average observed retention: {sum(avg_ret)/len(avg_ret):.1f}%" if avg_ret else "Retention not yet recorded.",
            "Note: Small sample correlations should guide experimentation rather than be treated as causal proof.",
        ]
        return " ".join(summary_lines)


class MockGeminiProvider(ResearchProvider, CreativeIntelligenceProvider):
    """Deterministic mock Gemini provider for automated unit and pipeline tests."""

    def research(self, request: ProductionRequest, channel: ChannelProfile, episode_dir: Path) -> ResearchReport:
        return ResearchReport(
            topic=request.topic,
            summary=(
                f"Mock research synthesis for '{request.topic}' grounded in the Katha Upanishad "
                "(Krishna Yajurveda), examining Nachiketa's dialogue with Yama on mortality and Atman."
            ),
            sources=[
                ResearchSource(
                    title="Katha Upanishad — Sacred-Texts / Olivelle Translation Reference",
                    url="https://sacred-texts.com/hin/sbe15/index.htm",
                    source_type="primary",
                    reliability_note="Classical Upanishadic source text",
                    is_observed=False,
                ),
                ResearchSource(
                    title="Stanford Encyclopedia of Philosophy — Shankara / Advaita Vedanta",
                    url="https://plato.stanford.edu/",
                    source_type="secondary",
                    reliability_note="Peer-reviewed philosophical encyclopedia",
                    is_observed=False,
                ),
            ],
            competitor_videos=[
                CompetitorInsight(
                    channel_name="Eternalised",
                    video_title="What the Upanishads Teach About Consciousness",
                    observed_views=None,
                    title_pattern="Curiosity + Ancient Text Authority",
                    thumbnail_pattern="Atmospheric golden-lit figure against dark backdrop",
                    is_observed=False,
                )
            ],
            key_claims=[
                ResearchClaim(
                    claim="Nachiketa asks Yama three boons, culminating in the mystery of what remains after death.",
                    evidence="Katha Upanishad 1.1.20 — Nachiketa refuses earthly wealth and asks about the Self.",
                    source_urls=["https://sacred-texts.com/hin/sbe15/index.htm"],
                    confidence="high",
                )
            ],
            common_misconceptions=[
                "Yama in the Katha Upanishad is not merely a terrifying destroyer, but a patient teacher testing sincerity."
            ],
            underexplored_perspectives=[
                "The contrast between Shreyas (the good) and Preyas (the merely pleasant) as a lens on modern attention."
            ],
            target_audience_analysis=channel.target_audience,
            narrative_opportunities=["Open in the silent ash-lit threshold of Yama's hall after three nights of waiting."],
            recommended_creative_directions=["Three-act mythic dialogue centered on refusal of illusion."],
            provider_mode="mock_test_provider",
        )

    def generate_script(
        self,
        request: ProductionRequest,
        channel: ChannelProfile,
        research: ResearchReport,
        performance_learnings: str,
        episode_dir: Path,
    ) -> ScriptPackage:
        scene_count = 3 if request.is_trailer_pilot else 5
        guide = VisualConsistencyGuide(
            art_direction="Atmospheric ancient Indian sacred realism blended with subtle celestial fantasy",
            color_palette=["#D4AF37", "#12172A", "#E86F3A", "#F5F1E6"],
            lighting_style="Warm oil-lamp chiaroscuro against deep indigo twilight",
            characters={
                "Nachiketa": "A poised young Vedic seeker, around 12 years old, draped in simple ochre linen, calm luminous eyes.",
                "Yama": "Regal, serene Lord of Death in obsidian and antique gold robes, dignified rather than monstrous.",
            },
            environments={
                "Yama_Threshold": "Monolithic carved basalt courtyard above swirling twilight clouds, lit by brass oil lamps."
            },
            costumes_and_props={"Fire_Altar": "Sacred carved stone brazier with rising golden embers"},
            camera_language="Slow meditative dolly movements, low-angle reverence, unhurried dissolves",
        )

        sample_scenes = [
            SceneSpec(
                scene_id="scene_01",
                sequence_number=1,
                title="Three Nights at Death's Threshold",
                narrative_purpose="Opening hook establishing stillness and stakes",
                emotional_beat="Quiet wonder and tension",
                narration_text=(
                    "For three nights without food or water, a boy waited alone at the threshold of Death. "
                    "Most mortals flee that door. Nachiketa knocked to ask what lies beyond it."
                ),
                duration_seconds=8.0,
                asset_type="animated_video",
                model_tier="video_clip_veo_fast",
                visual_prompt="Young Indian boy Nachiketa in simple ochre robe standing before towering carved basalt gates of Yama above twilight mist, warm oil lamps glowing, cinematic fantasy, 16:9.",
                motion_prompt="Slow cinematic push-in as mist drifts past glowing brass oil lamps.",
                camera_movement="dolly_in",
                sound_design="Distant Himalayan wind, low bronze bell resonance",
                musical_direction="Spare bansuri flute over deep tanpura drone",
            ),
            SceneSpec(
                scene_id="scene_02",
                sequence_number=2,
                title="The Temptation Refused",
                narrative_purpose="Reveal Nachiketa's incorruptible clarity",
                emotional_beat="Philosophical resolve",
                narration_text=(
                    "Yama offered him empires, gold, and centuries of pleasure. "
                    "Nachiketa looked at all of it and asked a single question: what good is fleeting power to one who has seen the end?"
                ),
                duration_seconds=8.0,
                asset_type="animated_still",
                model_tier="image_nano_banana",
                visual_prompt="Regal serene figure of Yama in dark obsidian and antique gold robes gesturing toward shimmering celestial visions of palaces and stars, chiaroscuro lighting, ancient temple hall.",
                motion_prompt="Gentle camera zoom toward Yama's calm expression.",
                camera_movement="zoom_in",
                sound_design="Soft crackling sacred fire embers",
                musical_direction="Swelling strings in minor raga",
            ),
            SceneSpec(
                scene_id="scene_03",
                sequence_number=3,
                title="The Razor's Edge",
                narrative_purpose="Deliver the core Katha Upanishad insight",
                emotional_beat="Luminous awakening",
                narration_text=(
                    "And so, in the Katha Upanishad, Death became the ultimate teacher—pointing beyond fear, "
                    "beyond the passing mind, toward the witness that never dies."
                ),
                duration_seconds=8.0,
                asset_type="animated_still",
                model_tier="image_nano_banana",
                visual_prompt="Sacred golden fire rising between Nachiketa and Yama dissolving into cosmic starlight geometry and serene Himalayan dawn, transcendent atmosphere.",
                motion_prompt="Slow majestic zoom-out revealing cosmic horizon.",
                camera_movement="zoom_out",
                sound_design="Resonant temple gong fading into stillness",
                musical_direction="Luminous meditative chord resolution",
            ),
        ]

        if scene_count > 3:
            sample_scenes.extend(
                [
                    SceneSpec(
                        scene_id="scene_04",
                        sequence_number=4,
                        title="The Chariot of the Self",
                        narrative_purpose="Illustrate the Katha Upanishad chariot metaphor",
                        emotional_beat="Clarity and contemplation",
                        narration_text=(
                            "Know the Self as the rider in the chariot, the body as the chariot itself, "
                            "the intellect as the charioteer, and the mind as the reins."
                        ),
                        duration_seconds=8.0,
                        asset_type="animated_still",
                        model_tier="image_nano_banana",
                        visual_prompt="Luminous cosmic golden chariot gliding across starlit clouds symbolizing intellect and stillness, cinematic fantasy art.",
                        camera_movement="pan_right",
                    ),
                    SceneSpec(
                        scene_id="scene_05",
                        sequence_number=5,
                        title="Arise, Awake",
                        narrative_purpose="Closing timeless invitation",
                        emotional_beat="Quiet awe",
                        narration_text="Arise, awake, and learn by approaching the wise—the path is sharp as a razor's edge, yet luminous to those who see.",
                        duration_seconds=7.0,
                        asset_type="animated_still",
                        model_tier="image_nano_banana",
                        visual_prompt="First golden rays of dawn breaking over misty Himalayan temple spires, tranquil eternal stillness.",
                        camera_movement="zoom_out",
                    ),
                ]
            )

        full_script = " ".join(s.narration_text for s in sample_scenes)
        return ScriptPackage(
            title_working=f"{request.topic} | {channel.name}",
            narrative_angle="A young seeker outwaits Death itself—turning mortality into the doorway of self-knowledge.",
            opening_hook=sample_scenes[0].narration_text,
            emotional_progression=["Quiet Wonder", "Moral Resolve", "Luminous Awakening"],
            full_narration_script=full_script,
            consistency_guide=guide,
            scenes=sample_scenes,
            closing_reflection="What remains when every passing illusion falls away?",
        )

    def verify_script(
        self,
        channel: ChannelProfile,
        research: ResearchReport,
        script: ScriptPackage,
        episode_dir: Path,
    ) -> tuple[VerificationReport, ScriptPackage | None]:
        checks = [
            VerificationItem(
                statement="Nachiketa waited three nights at Yama's abode and was granted three boons.",
                category="authentic_scripture",
                verdict="verified",
                notes="Consistent with Katha Upanishad 1.1.9–1.1.20.",
                source_urls=[s.url for s in research.sources if s.url],
            ),
            VerificationItem(
                statement="Atmospheric scene lighting and temple courtyard imagery",
                category="dramatic_interpretation",
                verdict="verified",
                notes="Clearly framed as visual dramatization supporting the philosophical dialogue.",
            ),
        ]
        return (
            VerificationReport(
                overall_passed=True,
                checks=checks,
                copyright_risks=[],
                originality_assessment="Original script synthesis; public domain ancient scripture.",
                revisions_applied=[],
            ),
            None,
        )

    def generate_packaging(
        self,
        request: ProductionRequest,
        channel: ChannelProfile,
        research: ResearchReport,
        script: ScriptPackage,
        total_duration_seconds: float,
        episode_dir: Path,
    ) -> dict[str, Any]:
        num_shorts = max(1, min(request.num_shorts, 5))
        shorts = []
        for i in range(1, num_shorts + 1):
            scene = script.scenes[(i - 1) % len(script.scenes)]
            shorts.append(
                {
                    "short_id": f"short_{i}",
                    "title": f"{scene.title} — Katha Upanishad",
                    "standalone_hook": scene.narration_text[:95],
                    "narrative_summary": scene.narrative_purpose,
                    "source_scene_ids": [scene.scene_id],
                    "start_seconds": 0.0,
                    "duration_seconds": max(6.0, min(40.0, scene.duration_seconds)),
                    "caption_lines": [scene.title, scene.narration_text[:80]],
                    "connection_to_long_form": f"Full inquiry: {script.title_working}",
                    "description": f"{scene.narration_text}\n\nWatch the full episode on {channel.name}.",
                    "hashtags": ["#Upanishads", "#Philosophy", "#Shorts"],
                }
            )

        return {
            "thumbnails": [
                {
                    "variant_id": "thumb_1",
                    "concept_name": "Boy Before Death's Gate",
                    "image_prompt": "Cinematic close portrait of young seeker Nachiketa lit by golden oil lamp facing shadowy monolithic temple doorway, dramatic contrast, no text.",
                    "overlay_text": "BEYOND DEATH",
                    "rationale": "Strong human focal subject with clear curiosity gap.",
                },
                {
                    "variant_id": "thumb_2",
                    "concept_name": "Three Questions to Yama",
                    "image_prompt": "Serene regal dark silhouette of Yama across glowing sacred fire embers, deep indigo and gold palette, no text.",
                    "overlay_text": "3 QUESTIONS",
                    "rationale": "High contrast numeral hook legible on mobile.",
                },
                {
                    "variant_id": "thumb_3",
                    "concept_name": "The Razor's Edge",
                    "image_prompt": "Luminous cosmic lotus and golden dawn rays breaking through obsidian stone pillars, minimalist mystic composition, no text.",
                    "overlay_text": "WHAT SURVIVES?",
                    "rationale": "Existential question suited to contemplative viewers.",
                },
            ],
            "shorts": shorts,
            "publishing": {
                "five_titles": [
                    "The Boy Who Asked Death Its Greatest Secret (Katha Upanishad)",
                    "What Happens After Death? Nachiketa's Ancient Question",
                    "Why a 12-Year-Old Refused Every Kingdom on Earth",
                    "Katha Upanishad Explained: The Dialogue Between Nachiketa and Death",
                    "The Secret Death Taught Nachiketa About Consciousness",
                ],
                "recommended_title": "The Boy Who Asked Death Its Greatest Secret (Katha Upanishad)",
                "recommended_thumbnail_id": "thumb_1",
                "title_thumbnail_rationale": "Pairs narrative curiosity in the title with 'BEYOND DEATH' visual tension without clutter.",
                "description": (
                    f"{script.narrative_angle}\n\n"
                    "Sources & References:\n"
                    "- Katha Upanishad (Krishna Yajurveda)\n"
                ),
                "chapters": [
                    {"time": "00:00", "title": s.title}
                    for s in script.scenes
                ],
                "source_references": [f"{s.title} — {s.url}" for s in research.sources],
                "hashtags": ["#Upanishads", "#AdvaitaVedanta", "#Philosophy"],
                "search_keywords": ["Katha Upanishad", "Nachiketa and Yama", "Advaita Vedanta", "consciousness"],
                "pinned_comment": "Which question of Nachiketa's resonates most with you today?",
                "suggested_publishing_sequence": [
                    "Publish long-form episode first.",
                    "Release Short 1 within 12 hours linking to the full episode.",
                    "Space Shorts 2 and 3 over the next 4 days.",
                ],
                "content_series_opportunities": ["Great Dialogues of the Upanishads"],
                "follow_up_video_ideas": ["Svetaketu and Tat Tvam Asi — Chandogya Upanishad"],
            },
        }

    def inspect_quality(
        self,
        video_path: Path,
        objective_checks: dict[str, Any],
        script: ScriptPackage,
        transcript_text: str,
        episode_dir: Path,
    ) -> QualityReport:
        passed = bool(objective_checks.get("passed", True))
        return QualityReport(
            passed=passed,
            objective_checks=objective_checks,
            multimodal_scores={
                "storytelling": 8,
                "opening_hook": 8,
                "visual_relevance": 8,
                "character_consistency": 8,
                "narration_continuity": 9,
                "subtitle_accuracy": 9,
                "pacing": 8,
                "overall_summary": "Mock inspection verified objective video/audio integrity.",
            },
            flagged_scenes=[],
            unresolved_warnings=[] if passed else list(objective_checks.get("issues", [])),
        )

    def analyze_analytics(self, channel: ChannelProfile, records: list[AnalyticsRecord]) -> str:
        return f"Mock analytics summary for {channel.name}: {len(records)} record(s) analyzed."
