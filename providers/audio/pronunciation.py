from __future__ import annotations

import re


def apply_pronunciation_dict(text: str, pronunciation_dict: dict[str, str] | None) -> str:
    """Replace domain terms with phonetic spellings for speech synthesis only (subtitles keep original text)."""
    if not pronunciation_dict or not text:
        return text

    result = text
    # Sort longest-first so "Katha Upanishad" matches before "Upanishad"
    for term in sorted(pronunciation_dict.keys(), key=len, reverse=True):
        phonetic = pronunciation_dict[term]
        pattern = re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE)
        result = pattern.sub(phonetic, result)
    return result
