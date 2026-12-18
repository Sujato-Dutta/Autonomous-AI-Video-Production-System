from __future__ import annotations

import shutil
import sys
import urllib.request
import uuid
from pathlib import Path

# Ensure workspace root is importable when launched via `streamlit run app/dashboard.py`
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

from app.factory import build_orchestrator
from core.config import load_channel_profiles, load_settings, save_channel_profile
from core.models import (
    AnalyticsRecord,
    ChannelProfile,
    ProductionRequest,
    ProductionStage,
    RunStatus,
    STAGE_ORDER,
)
from providers.browser.handoff import HandoffManager


st.set_page_config(
    page_title="Content Production Studio",
    page_icon="🎬",
    layout="wide",
)


def _check_cdp(cdp_url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{cdp_url.rstrip('/')}/json/version", timeout=1.0) as r:
            return r.status == 200
    except Exception:
        return False


def main() -> None:
    settings = load_settings()
    channels = load_channel_profiles()

    st.sidebar.title("🎬 Content Production Studio")
    st.sidebar.caption("Local-First Autonomous Video Studio • Max Extra Spend: ₹0")

    engine_mode = st.sidebar.selectbox(
        "Intelligence & Visual Mode",
        options=["live", "mock"],
        format_func=lambda x: "Live (Gemini / Flow + Resumable Handoff)" if x == "live" else "Local Dry-Run (Mock Providers, 0 Credits)",
    )
    audio_mode = st.sidebar.selectbox(
        "Audio Mode",
        options=["local", "mock"],
        format_func=lambda x: "Local TTS (Kokoro ONNX / Windows SAPI5)" if x == "local" else "Mock Audio (Fast Test Tone)",
    )
    gemini_mode = st.sidebar.selectbox(
        "Gemini Interaction",
        options=["auto", "manual_handoff", "cdp"],
        format_func=lambda x: {
            "auto": "Auto (Chrome CDP -> Manual Handoff fallback)",
            "manual_handoff": "Manual Handoff (Prompt/JSON Paste)",
            "cdp": "Chrome CDP Only",
        }[x],
    )

    orch, settings, store = build_orchestrator(
        mode=engine_mode,
        audio_mode=audio_mode,
        gemini_mode=gemini_mode,
    )

    nav = st.sidebar.radio(
        "Workspace",
        [
            "New Production",
            "Production Review & Control",
            "Channel Profiles",
            "Analytics & Learning",
            "Environment Status",
        ],
    )

    if nav == "New Production":
        _render_new_production(orch, channels, settings)
    elif nav == "Production Review & Control":
        _render_review_dashboard(orch, store)
    elif nav == "Channel Profiles":
        _render_channel_profiles(channels)
    elif nav == "Analytics & Learning":
        _render_analytics(orch, store, channels)
    else:
        _render_environment_status(settings)


def _render_new_production(orch, channels: dict[str, ChannelProfile], settings: dict) -> None:
    st.header("Create New Video Production")
    if not channels:
        st.warning("No channel profiles found. Please create one under Channel Profiles.")
        return

    channel_ids = list(channels.keys())
    selected_cid = st.selectbox(
        "Channel Profile",
        options=channel_ids,
        format_func=lambda cid: f"{channels[cid].name} ({cid})",
    )
    ch = channels[selected_cid]

    with st.form("new_production_form"):
        topic = st.text_input(
            "Video Topic *",
            placeholder="e.g., The Boy Who Asked Death Its Greatest Secret — Nachiketa and the Katha Upanishad",
        )
        additional_info = st.text_area(
            "Additional Information (Optional)",
            placeholder="Specific focus, scriptural verses to highlight, tone notes...",
            height=90,
        )
        ref_links_raw = st.text_area(
            "Reference Links (one URL per line, optional)",
            height=60,
        )
        uploaded_refs = st.file_uploader(
            "Reference Documents or Images (optional)",
            accept_multiple_files=True,
        )

        col1, col2, col3 = st.columns(3)
        with col1:
            target_duration = st.number_input(
                "Target Duration (minutes)",
                min_value=0.5,
                max_value=60.0,
                value=float(ch.preferred_episode_duration_minutes),
                step=0.5,
            )
            language = st.text_input("Language", value=ch.preferred_language)
        with col2:
            visual_style = st.selectbox(
                "Visual Style",
                options=[
                    "Cinematic fantasy",
                    "Historical reconstruction",
                    "Photorealistic documentary",
                    "Mythological worlds",
                    "Cosmic and surreal environments",
                    "Animated educational explainers",
                    "Abstract philosophical visualization",
                    "Futuristic science fiction",
                ],
                index=0,
            )
            narration_style = st.text_input("Narration Style", value=ch.narration_style)
        with col3:
            max_budget = st.number_input(
                "Max Generation Budget (Credits)",
                min_value=0,
                max_value=5000,
                value=int(settings.get("budget", {}).get("default_max_credits", 200)),
                step=10,
            )
            num_shorts = st.slider("Number of Shorts", min_value=1, max_value=5, value=3)

        col4, col5 = st.columns(2)
        with col4:
            aspect_ratio = st.selectbox("Aspect Ratio", ["16:9", "9:16"], index=0)
            resolution = st.selectbox("Resolution", ["1920x1080", "1280x720"], index=0)
        with col5:
            is_trailer = st.checkbox(
                "Proof-of-Concept Trailer Mode (3 scenes, minimal credits)",
                value=True,
            )

        submitted = st.form_submit_button("🚀 Generate Production", type="primary")

    if submitted:
        if not topic.strip():
            st.error("Please enter a mandatory Video Topic.")
            return

        ref_links = [ln.strip() for ln in ref_links_raw.splitlines() if ln.strip()]
        req = ProductionRequest(
            topic=topic.strip(),
            additional_info=additional_info.strip(),
            reference_links=ref_links,
            channel_id=ch.channel_id,
            target_duration_minutes=float(target_duration),
            language=language.strip() or "en",
            visual_style=visual_style,
            narration_style=narration_style.strip(),
            max_budget_credits=int(max_budget),
            num_shorts=int(num_shorts),
            aspect_ratio=aspect_ratio,
            resolution=resolution,
            is_trailer_pilot=bool(is_trailer),
        )
        manifest = orch.create_production(req, ch)
        ep_dir = Path(manifest.project_dir)
        if uploaded_refs:
            ref_dir = ep_dir / "research" / "references"
            ref_dir.mkdir(parents=True, exist_ok=True)
            saved_paths = []
            for uf in uploaded_refs:
                out_f = ref_dir / uf.name
                out_f.write_bytes(uf.getbuffer())
                saved_paths.append(str(out_f))
            manifest.request.reference_files = saved_paths
            orch.store.save_manifest(manifest)

        with st.spinner("Running production pipeline..."):
            result = orch.run_until_approval(manifest.episode_id)

        st.session_state["active_episode_id"] = result.episode_id
        if result.run_status == RunStatus.PAUSED_HANDOFF:
            st.warning(
                f"Production `{result.slug}` created and paused for handoff. "
                "Open **Production Review & Control** to complete the prompt/asset step and resume."
            )
        elif result.run_status == RunStatus.PAUSED_QUOTA:
            st.warning(f"Production `{result.slug}` paused to stay within included credit budget.")
        else:
            st.success(f"Production `{result.slug}` reached stage `{result.current_stage.value}`!")


def _render_review_dashboard(orch, store) -> None:
    st.header("Production Review & Approval Dashboard")
    episodes = store.list_episodes()
    if not episodes:
        st.info("No episodes created yet. Start one in **New Production**.")
        return

    default_id = st.session_state.get("active_episode_id", episodes[0]["episode_id"])
    ep_ids = [e["episode_id"] for e in episodes]
    idx = ep_ids.index(default_id) if default_id in ep_ids else 0
    selected_id = st.selectbox(
        "Select Production",
        options=ep_ids,
        index=idx,
        format_func=lambda eid: next(
            (f"{e['topic']} [{e['current_stage']} | {e['run_status']}]" for e in episodes if e["episode_id"] == eid),
            eid,
        ),
    )
    st.session_state["active_episode_id"] = selected_id
    manifest = store.load_manifest(selected_id)
    if not manifest:
        return

    # Stage progress & lifecycle controls
    completed_count = len(manifest.completed_stages)
    st.progress(min(1.0, completed_count / len(STAGE_ORDER)))
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Current Stage", manifest.current_stage.value)
    c2.metric("Run Status", manifest.run_status.value)
    c3.metric(
        "Credits Used",
        f"{max(manifest.budget.observed_consumed, manifest.budget.estimated_consumed)} / {manifest.budget.max_budget_credits}",
        help="Shows observed credits if recorded, otherwise estimated credits.",
    )
    c4.metric("Shorts Ready", len([s for s in manifest.shorts if s.output_video_path]))

    btn_col1, btn_col2, btn_col3 = st.columns(3)
    if btn_col1.button("▶️ Resume / Run Pipeline"):
        with st.spinner("Resuming production..."):
            manifest = orch.run_until_approval(manifest.episode_id)
        st.rerun()
    if btn_col2.button("⏹️ Cancel Run"):
        store.request_cancel(manifest.episode_id)
        st.rerun()
    if btn_col3.button("🔄 Refresh"):
        st.rerun()

    # Pending manual handoff helper
    if manifest.pending_handoffs:
        st.subheader("Pending Resumable Handoff")
        ep_dir = Path(manifest.project_dir)
        hm = HandoffManager(ep_dir)
        for ho in manifest.pending_handoffs:
            st.warning(ho.get("instructions", "Manual step required"))
            prompt_p = Path(ho["prompt_path"])
            if prompt_p.exists():
                st.text_area("Prompt to Copy", prompt_p.read_text(encoding="utf-8"), height=180)
            stage_key = ho["stage"]
            if stage_key.startswith("flow_"):
                target_p = Path(ho["expected_output_path"])
                up = st.file_uploader(
                    f"Upload downloaded asset for {stage_key} ({target_p.name})",
                    type=["mp4", "mov", "webm", "png", "jpg", "jpeg"],
                    key=f"up_{stage_key}",
                )
                if up and st.button("Save Asset & Resume", key=f"btn_{stage_key}"):
                    out = target_p.parent / f"{target_p.stem}{Path(up.name).suffix.lower()}"
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(up.getbuffer())
                    orch.run_until_approval(manifest.episode_id)
                    st.rerun()
            else:
                pasted = st.text_area(f"Paste Gemini JSON response for {stage_key}", height=160, key=f"paste_{stage_key}")
                if st.button("Save Response & Resume", key=f"save_{stage_key}"):
                    try:
                        hm.save_response_text(stage_key, pasted)
                        orch.run_until_approval(manifest.episode_id)
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Invalid JSON response: {exc}")

    # Main review tabs
    tabs = st.tabs(
        [
            "🎥 Video & QC",
            "📱 Shorts & Reels",
            "🖼️ Thumbnails",
            "📝 Metadata & References",
            "🎬 Scenes & Regeneration",
            "💳 Credits & Events",
        ]
    )

    with tabs[0]:
        if manifest.final_video_path and Path(manifest.final_video_path).exists():
            st.video(manifest.final_video_path)
        else:
            st.info("Final video not rendered yet.")

        if manifest.quality_report:
            st.subheader("Quality Inspection Report")
            st.write("Passed:", manifest.quality_report.passed)
            if manifest.quality_report.unresolved_warnings:
                for w in manifest.quality_report.unresolved_warnings:
                    st.warning(w)
            st.json(manifest.quality_report.objective_checks)
            st.json(manifest.quality_report.multimodal_scores)

        st.divider()
        st.subheader("Human Approval & Export")
        notes = st.text_input("Approval / Change Notes", value=manifest.approval_notes)
        ac1, ac2, ac3 = st.columns(3)
        if ac1.button("✅ Approve Production", type="primary"):
            orch.approve_episode(manifest.episode_id, notes)
            st.success("Production approved!")
            st.rerun()

        approved = ProductionStage.APPROVED in manifest.completed_stages
        if ac2.button("📦 Export Complete Package", disabled=not approved):
            orch.export_approved_episode(manifest.episode_id)
            st.success("Exported complete publishing package!")
            st.rerun()

        if ac3.button("📝 Request Script/Edit Changes"):
            if notes.strip():
                manifest.approval_notes = notes.strip()
                store.invalidate_from_stage(manifest, ProductionStage.SCRIPT_GENERATED)
                st.info("Invalidated from script stage with your notes. Click Resume to regenerate.")
                st.rerun()

        if manifest.exported_package_path:
            st.success(f"Export directory: `{manifest.exported_package_path}`")

    with tabs[1]:
        if not manifest.shorts:
            st.info("No Shorts generated yet.")
        for sh in manifest.shorts:
            st.subheader(f"{sh.short_id}: {sh.title}")
            st.caption(f"Hook: {sh.standalone_hook}")
            if sh.output_video_path and Path(sh.output_video_path).exists():
                st.video(sh.output_video_path)
            st.write("Platform exports:", sh.platform_exports)
            if st.button(f"Re-render {sh.short_id}", key=f"rerender_{sh.short_id}"):
                orch.rerender_short(manifest.episode_id, sh.short_id)
                st.rerun()

    with tabs[2]:
        if st.button("Regenerate All Thumbnails"):
            orch.regenerate_thumbnails(manifest.episode_id)
            st.rerun()
        cols = st.columns(3)
        for i, thumb in enumerate(manifest.thumbnails):
            with cols[i % 3]:
                st.subheader(thumb.concept_name)
                if thumb.final_image_path and Path(thumb.final_image_path).exists():
                    st.image(thumb.final_image_path, use_container_width=True)
                new_overlay = st.text_input("Overlay Text", value=thumb.overlay_text, key=f"ov_{thumb.variant_id}")
                if st.button("Re-compose Overlay", key=f"comp_{thumb.variant_id}"):
                    thumb.overlay_text = new_overlay
                    if thumb.raw_image_path and Path(thumb.raw_image_path).exists():
                        orch.thumbnail_composer.compose(
                            thumb,
                            Path(thumb.raw_image_path),
                            Path(thumb.final_image_path or (Path(manifest.project_dir) / "thumbnails" / f"{thumb.variant_id}.jpg")),
                            manifest.channel,
                        )
                        store.save_manifest(manifest)
                        st.rerun()

    with tabs[3]:
        if manifest.publishing:
            pub = manifest.publishing
            rec_title = st.text_input("Recommended Title", value=pub.recommended_title)
            st.write("Alternative Titles:", pub.five_titles)
            desc = st.text_area("Description", value=pub.description, height=180)
            pinned = st.text_input("Pinned Comment", value=pub.pinned_comment)
            keywords = st.text_input("Keywords (comma-separated)", value=", ".join(pub.search_keywords))
            if st.button("Save Metadata Edits"):
                pub.recommended_title = rec_title
                pub.description = desc
                pub.pinned_comment = pinned
                pub.search_keywords = [k.strip() for k in keywords.split(",") if k.strip()]
                store.save_manifest(manifest)
                st.success("Metadata updated.")
            st.write("Chapters:", pub.chapters)
            st.write("Hashtags:", pub.hashtags)
            st.write("Policy Note:", pub.disclosure_note)

        if manifest.research:
            st.subheader("Research References")
            for src in manifest.research.sources:
                st.markdown(f"- **{src.title}** ({src.source_type}, observed={src.is_observed}): {src.url}")

    with tabs[4]:
        if st.button("🔊 Replace / Regenerate All Narration"):
            orch.regenerate_narration(manifest.episode_id)
            st.rerun()
        if manifest.script:
            for sc in manifest.script.scenes:
                with st.expander(f"{sc.sequence_number}. {sc.title} ({sc.asset_type} | {sc.status})"):
                    st.write("Narration:", sc.narration_text)
                    st.write("Visual Prompt:", sc.visual_prompt)
                    st.write("Asset:", sc.asset_path)
                    st.write("Audio:", sc.audio_path)
                    if st.button(f"Regenerate {sc.scene_id}", key=f"regen_{sc.scene_id}"):
                        orch.regenerate_scene(manifest.episode_id, sc.scene_id)
                        st.rerun()

    with tabs[5]:
        st.subheader("Budget & Credit Ledger")
        st.write(
            f"Max Budget: {manifest.budget.max_budget_credits} | "
            f"Reserved for Corrections: {manifest.budget.reserved_for_corrections} | "
            f"Estimated Consumed: {manifest.budget.estimated_consumed} | "
            f"Observed Consumed: {manifest.budget.observed_consumed}"
        )
        if manifest.budget.ledger:
            st.dataframe([e.model_dump() for e in manifest.budget.ledger])
        st.subheader("Stage Event Log")
        st.dataframe(store.get_events(manifest.episode_id))


def _render_channel_profiles(channels: dict[str, ChannelProfile]) -> None:
    st.header("Channel Profiles")
    for cid, ch in channels.items():
        with st.expander(f"{ch.name} (`{cid}`)", expanded=(cid == "transcendent_minds")):
            st.write(ch.description)
            st.write("**Audience:**", ch.target_audience)
            st.write("**Content Pillars:**", ", ".join(ch.content_pillars))
            st.write("**Visual Identity:**", ch.visual_identity)
            st.write("**Editorial Restrictions:**", ch.editorial_restrictions)

    st.subheader("Create New Channel Profile")
    with st.form("new_channel"):
        cid = st.text_input("Channel ID (slug)", placeholder="cosmic_frontiers")
        name = st.text_input("Channel Name", placeholder="Cosmic Frontiers")
        desc = st.text_area("Description")
        audience = st.text_input("Target Audience", value="Global curious English-speaking viewers")
        pillars = st.text_input("Content Pillars (comma-separated)", value="Science, Artificial Intelligence, Philosophy")
        visual_id = st.text_area("Visual Identity")
        restrictions = st.text_area("Editorial Restrictions (one per line)")
        if st.form_submit_button("Save Channel Profile"):
            if not cid.strip() or not name.strip():
                st.error("Channel ID and Name are required.")
            else:
                prof = ChannelProfile(
                    channel_id=cid.strip(),
                    name=name.strip(),
                    description=desc.strip(),
                    target_audience=audience.strip(),
                    content_pillars=[p.strip() for p in pillars.split(",") if p.strip()],
                    visual_identity=visual_id.strip(),
                    editorial_restrictions=[r.strip() for r in restrictions.splitlines() if r.strip()],
                )
                save_channel_profile(prof)
                st.success(f"Saved channel profile `{cid}`!")
                st.rerun()


def _render_analytics(orch, store, channels: dict[str, ChannelProfile]) -> None:
    st.header("Performance Analytics & Learning Engine")
    cid = st.selectbox("Channel", list(channels.keys()))
    with st.form("manual_analytics"):
        title = st.text_input("Episode Title")
        ep_id = st.text_input("Episode ID", value="manual")
        c1, c2, c3, c4 = st.columns(4)
        views = c1.number_input("Views", min_value=0, value=0)
        impressions = c2.number_input("Impressions", min_value=0, value=0)
        ctr = c3.number_input("CTR (%)", min_value=0.0, max_value=100.0, value=0.0)
        retention = c4.number_input("Retention (%)", min_value=0.0, max_value=100.0, value=0.0)
        if st.form_submit_button("Add Analytics Record"):
            rec = AnalyticsRecord(
                record_id=uuid.uuid4().hex[:10],
                channel_id=cid,
                episode_id=ep_id,
                title=title or "Untitled",
                views=int(views),
                impressions=int(impressions),
                ctr_percent=float(ctr),
                retention_percent=float(retention),
                source="manual_import",
            )
            orch.analytics.add_record(rec)
            st.success("Analytics record saved.")

    csv_file = st.file_uploader("Or Import YouTube Studio CSV", type=["csv"])
    if csv_file and st.button("Import CSV"):
        count = orch.analytics.import_csv_text(csv_file.getvalue().decode("utf-8", errors="replace"), cid)
        st.success(f"Imported {count} record(s).")

    records = store.list_analytics(cid)
    if records:
        st.dataframe([r.model_dump() for r in records])
        st.info(orch.analytics.summarize_learnings(channels[cid], orch.creative_provider))


def _render_environment_status(settings: dict) -> None:
    st.header("Environment & Feasibility Status")
    paths = settings["paths"]
    ffmpeg_ok = Path(paths["ffmpeg_bin"]).exists() or shutil.which("ffmpeg") is not None
    ffprobe_ok = Path(paths["ffprobe_bin"]).exists() or shutil.which("ffprobe") is not None
    cdp_ok = _check_cdp(settings["browser"]["chrome_cdp_url"])

    st.write("- **FFmpeg binary:**", "✅ Available" if ffmpeg_ok else "❌ Missing", f"(`{paths['ffmpeg_bin']}`)")
    st.write("- **FFprobe binary:**", "✅ Available" if ffprobe_ok else "❌ Missing", f"(`{paths['ffprobe_bin']}`)")
    st.write("- **Chrome CDP (port 9222):**", "✅ Reachable" if cdp_ok else "⚠️ Not detected (Resumable Manual Handoff active)")
    st.write("- **Max Additional Spend:**", f"₹{settings['app']['max_additional_spend']}")


if __name__ == "__main__":
    main()
