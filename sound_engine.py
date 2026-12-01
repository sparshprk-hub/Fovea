"""Pure-Python harmonic sine-wave chime synthesis and playback."""

from __future__ import annotations

import io
import logging
import math
import os
import struct
import subprocess
import sys
import tempfile
import wave
from abc import ABC, abstractmethod
from pathlib import Path

logger = logging.getLogger("focus_timer.sound")

SAMPLE_RATE = 44100


def synthesize_chime_wav(
    notes_hz: tuple[float, ...],
    note_duration: float = 0.28,
    tail_duration: float = 0.45,
    amplitude: float = 0.24,
) -> bytes:
    """Synthesize a soft harmonic chord/arpeggio into in-memory 16-bit PCM WAV bytes."""
    total_duration = note_duration * len(notes_hz) + tail_duration
    total_samples = int(SAMPLE_RATE * total_duration)
    buf = [0.0] * total_samples

    attack_samples = max(1, int(SAMPLE_RATE * 0.018))

    for idx, freq in enumerate(notes_hz):
        start_sample = int(idx * note_duration * SAMPLE_RATE)
        note_len = total_samples - start_sample
        for n in range(note_len):
            t = n / SAMPLE_RATE
            env_attack = min(1.0, n / attack_samples)
            env_decay = math.exp(-4.2 * t)
            envelope = env_attack * env_decay
            sample = (
                0.72 * math.sin(2.0 * math.pi * freq * t)
                + 0.20 * math.sin(2.0 * math.pi * (freq * 2.0) * t)
                + 0.08 * math.sin(2.0 * math.pi * (freq * 3.0) * t)
            )
            buf[start_sample + n] += amplitude * envelope * sample

    wav_io = io.BytesIO()
    with wave.open(wav_io, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for val in buf:
            clamped = max(-0.98, min(0.98, val))
            frames.extend(struct.pack("<h", int(clamped * 32767)))
        wf.writeframes(bytes(frames))
    return wav_io.getvalue()


class SoundBackend(ABC):
    """Abstract audio playback backend."""

    @abstractmethod
    def play_wav(self, wav_bytes: bytes, cue_name: str) -> None:
        """Play synthesized WAV bytes for the named cue."""


class NullSoundBackend(SoundBackend):
    """Silent backend for unit tests and headless simulations."""

    def __init__(self) -> None:
        self.played_cues: list[str] = []

    def play_wav(self, wav_bytes: bytes, cue_name: str) -> None:
        if wav_bytes:
            self.played_cues.append(cue_name)


class WindowsSoundBackend(SoundBackend):
    """Non-blocking Windows audio playback via winsound."""

    def play_wav(self, wav_bytes: bytes, cue_name: str) -> None:
        if sys.platform != "win32":
            return
        try:
            import winsound

            winsound.PlaySound(wav_bytes, winsound.SND_MEMORY | winsound.SND_ASYNC)
        except Exception as exc:
            logger.warning("Audio playback failed for %s: %s", cue_name, exc)


class MacOSSoundBackend(SoundBackend):
    """Non-blocking macOS audio playback via afplay."""

    def __init__(self) -> None:
        self._cached_files: dict[str, Path] = {}

    def play_wav(self, wav_bytes: bytes, cue_name: str) -> None:
        try:
            wav_path = self._cached_files.get(cue_name)
            if wav_path is None or not wav_path.exists():
                wav_path = Path(tempfile.gettempdir()) / f"fovea_{cue_name}.wav"
                wav_path.write_bytes(wav_bytes)
                self._cached_files[cue_name] = wav_path
            subprocess.Popen(
                ["afplay", str(wav_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as exc:
            logger.warning("macOS audio playback failed for %s: %s", cue_name, exc)


def default_sound_backend() -> SoundBackend:
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return NullSoundBackend()
    if sys.platform == "win32":
        return WindowsSoundBackend()
    if sys.platform == "darwin":
        return MacOSSoundBackend()
    return NullSoundBackend()


class SoundEngine:
    """Synthesizes and plays soft focus/break chimes while respecting mute state."""

    def __init__(self, backend: SoundBackend | None = None, muted: bool = False) -> None:
        self.backend: SoundBackend = backend or default_sound_backend()
        self.muted: bool = muted
        # Pre-generate warm harmonic chimes once at startup
        self._chimes: dict[str, bytes] = {
            "focus_start": synthesize_chime_wav((523.25, 659.25), note_duration=0.14, tail_duration=0.35),
            "break_start": synthesize_chime_wav((659.25, 523.25, 392.00), note_duration=0.16, tail_duration=0.45),
            "break_ready": synthesize_chime_wav((523.25, 659.25, 783.99), note_duration=0.15, tail_duration=0.55),
        }

    def set_muted(self, muted: bool) -> None:
        self.muted = bool(muted)
        logger.info("Sound muted=%s", self.muted)

    def _play(self, cue_name: str) -> None:
        if self.muted:
            logger.debug("Sound cue '%s' suppressed (muted).", cue_name)
            return
        wav_bytes = self._chimes.get(cue_name)
        if wav_bytes:
            self.backend.play_wav(wav_bytes, cue_name)

    def play_focus_start(self) -> None:
        self._play("focus_start")

    def play_break_start(self) -> None:
        self._play("break_start")

    def play_break_ready(self) -> None:
        self._play("break_ready")
