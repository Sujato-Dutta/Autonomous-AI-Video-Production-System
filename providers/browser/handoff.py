from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def extract_json_payload(raw_text: str) -> Any:
    """Extract JSON object/array from raw Gemini response text (handles ```json fences)."""
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Try locating outermost { ... } or [ ... ]
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidate = text[first_brace : last_brace + 1]
        return json.loads(candidate)

    raise ValueError("Could not parse valid JSON from response text.")


class HandoffManager:
    """Manages deterministic prompt/response handoff files when live browser automation is paused or unavailable."""

    def __init__(self, episode_dir: Path) -> None:
        self.handoffs_dir = episode_dir / "handoffs"
        self.handoffs_dir.mkdir(parents=True, exist_ok=True)

    def prompt_file(self, stage_key: str) -> Path:
        return self.handoffs_dir / f"{stage_key}_prompt.txt"

    def response_file(self, stage_key: str) -> Path:
        return self.handoffs_dir / f"{stage_key}_response.json"

    def write_prompt(self, stage_key: str, prompt_text: str) -> Path:
        p = self.prompt_file(stage_key)
        p.write_text(prompt_text, encoding="utf-8")
        return p

    def read_response_json(self, stage_key: str) -> Any | None:
        r = self.response_file(stage_key)
        if not r.exists():
            return None
        raw = r.read_text(encoding="utf-8").strip()
        if not raw:
            return None
        return extract_json_payload(raw)

    def save_response_text(self, stage_key: str, raw_text: str) -> Path:
        parsed = extract_json_payload(raw_text)
        r = self.response_file(stage_key)
        r.write_text(json.dumps(parsed, indent=2, ensure_ascii=False), encoding="utf-8")
        return r
