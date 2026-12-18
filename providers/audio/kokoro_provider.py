from __future__ import annotations

import logging
import math
import subprocess
import urllib.request
import wave
from pathlib import Path

import numpy as np
import soundfile as sf

from providers.audio.pronunciation import apply_pronunciation_dict
from providers.base import AudioGenerationProvider

logger = logging.getLogger(__name__)

KOKORO_MODEL_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
)
KOKORO_VOICES_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"
)


def measure_wav_duration(wav_path: Path) -> float:
    info = sf.info(str(wav_path))
    return float(info.duration)


class LocalTTSProvider(AudioGenerationProvider):
    """
    Free local narration fallback using Kokoro ONNX (Apache-2.0),
    with automatic fallback to Windows built-in SAPI5 speech synthesis if offline.
    """

    def __init__(
        self,
        model_dir: str | Path,
        default_voice: str = "am_michael",
        default_speed: float = 0.96,
        auto_download: bool = True,
    ) -> None:
        self.model_dir = Path(model_dir)
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self.model_path = self.model_dir / "kokoro-v1.0.onnx"
        self.voices_path = self.model_dir / "voices-v1.0.bin"
        self.default_voice = default_voice
        self.default_speed = default_speed
        self.auto_download = auto_download
        self._kokoro = None

    def ensure_kokoro_models(self) -> bool:
        if self.model_path.exists() and self.voices_path.exists():
            return True
        if not self.auto_download:
            return False
        try:
            if not self.model_path.exists():
                logger.info("Downloading Kokoro ONNX model to %s", self.model_path)
                urllib.request.urlretrieve(KOKORO_MODEL_URL, str(self.model_path))
            if not self.voices_path.exists():
                logger.info("Downloading Kokoro voices file to %s", self.voices_path)
                urllib.request.urlretrieve(KOKORO_VOICES_URL, str(self.voices_path))
            return self.model_path.exists() and self.voices_path.exists()
        except Exception as exc:
            logger.warning("Could not download Kokoro models (%s); will fall back to Windows SAPI5.", exc)
            return False

    def _get_kokoro(self):
        if self._kokoro is not None:
            return self._kokoro
        if not self.ensure_kokoro_models():
            return None
        from kokoro_onnx import Kokoro

        self._kokoro = Kokoro(str(self.model_path), str(self.voices_path))
        return self._kokoro

    def _synthesize_sapi5(self, text: str, output_path: Path) -> tuple[Path, float]:
        """Zero-cost Windows native speech fallback via System.Speech."""
        escaped = text.replace("'", "''")
        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate = -1; "
            f"$s.SetOutputToWaveFile('{str(output_path)}'); "
            f"$s.Speak('{escaped}'); "
            "$s.Dispose()"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            check=True,
            capture_output=True,
            text=True,
        )
        return output_path, measure_wav_duration(output_path)

    def synthesize(
        self,
        text: str,
        output_path: Path,
        voice: str = "am_michael",
        speed: float = 0.96,
        pronunciation_dict: dict[str, str] | None = None,
    ) -> tuple[Path, float]:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        spoken_text = apply_pronunciation_dict(text, pronunciation_dict)
        kokoro = self._get_kokoro()
        if kokoro is not None:
            try:
                samples, sample_rate = kokoro.create(
                    spoken_text,
                    voice=voice or self.default_voice,
                    speed=speed or self.default_speed,
                    lang="en-us",
                )
                sf.write(str(output_path), samples, sample_rate)
                return output_path, float(len(samples) / sample_rate)
            except Exception as exc:
                logger.warning("Kokoro synthesis failed (%s); falling back to Windows SAPI5.", exc)

        return self._synthesize_sapi5(spoken_text, output_path)


class MockAudioProvider(AudioGenerationProvider):
    """Deterministic offline audio generator for automated unit and integration tests."""

    def synthesize(
        self,
        text: str,
        output_path: Path,
        voice: str = "am_michael",
        speed: float = 0.96,
        pronunciation_dict: dict[str, str] | None = None,
    ) -> tuple[Path, float]:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        _ = apply_pronunciation_dict(text, pronunciation_dict)
        words = max(3, len(text.split()))
        duration_s = round(max(1.5, min(6.0, words * 0.25)), 2)
        sr = 24000
        n_samples = int(duration_s * sr)
        t = np.linspace(0, duration_s, n_samples, endpoint=False)
        # Gentle audible tone (-24 dBFS) so objective audio checks detect real signal
        audio = (0.06 * np.sin(2 * math.pi * 220.0 * t)).astype(np.float32)
        with wave.open(str(output_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
            wf.writeframes(pcm.tobytes())
        return output_path, duration_s
