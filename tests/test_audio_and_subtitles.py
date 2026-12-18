from __future__ import annotations

from pathlib import Path

from core.models import Timeline, TimelineSegment
from production.subtitles import SubtitleGenerator
from providers.audio import MockAudioProvider, apply_pronunciation_dict


def test_pronunciation_dictionary_longest_match_first() -> None:
    pdict = {
        "Upanishad": "Oo-pa-nee-shad",
        "Katha Upanishad": "Ka-tha Oo-pa-nee-shad",
        "Nachiketa": "Naa-chee-kay-taa",
    }
    text = "Nachiketa spoke in the Katha Upanishad and another Upanishad."
    out = apply_pronunciation_dict(text, pdict)
    assert "Naa-chee-kay-taa" in out
    assert "Ka-tha Oo-pa-nee-shad" in out
    assert out.count("Oo-pa-nee-shad") == 2


def test_mock_audio_and_script_aligned_subtitles(tmp_path: Path) -> None:
    audio = MockAudioProvider()
    wav_path, dur = audio.synthesize(
        "For three nights a boy waited at the threshold of Death.",
        tmp_path / "s1.wav",
    )
    assert wav_path.exists()
    assert dur >= 1.5

    tl = Timeline(
        segments=[
            TimelineSegment(
                scene_id="scene_01",
                media_path="a.png",
                audio_path=str(wav_path),
                start_seconds=0.0,
                duration_seconds=5.0,
            )
        ],
        total_duration_seconds=5.0,
    )
    subgen = SubtitleGenerator()
    srt, transcript = subgen.generate_from_timeline_script(
        tl,
        {"scene_01": "For three nights a boy waited at the threshold of Death."},
        tmp_path / "sub.srt",
    )
    assert srt.exists()
    content = srt.read_text(encoding="utf-8")
    assert "00:00:00,000 -->" in content
    assert "Nachiketa" not in content
    assert "threshold of Death" in transcript
