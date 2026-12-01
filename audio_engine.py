"""Procedural ambient noise synthesis and fade-managed QtMultimedia playback."""

from __future__ import annotations

import logging
import math
import os
import random
import struct
from typing import Optional

from PySide6.QtCore import QByteArray, QIODevice, QObject, QTimer

from config import AMBIENT_MODES

logger = logging.getLogger("focus_timer.ambient")

AMBIENT_SAMPLE_RATE = 22050


def synthesize_noise_pcm(
    mode: str,
    duration_seconds: float = 2.0,
    sample_rate: int = AMBIENT_SAMPLE_RATE,
) -> bytes:
    """Synthesize a seamless loopable 16-bit signed mono PCM buffer in pure Python."""
    if mode not in AMBIENT_MODES or mode == "Off":
        return b""

    num_samples = max(sample_rate, int(duration_seconds * sample_rate))
    rng = random.Random(2026)
    samples = [0.0] * num_samples

    if mode == "White Noise":
        prev = 0.0
        for i in range(num_samples):
            w = rng.uniform(-1.0, 1.0)
            # Gentle low-pass smoothing so white noise isn't harsh
            prev = 0.65 * prev + 0.35 * w
            samples[i] = prev * 0.24

    elif mode == "Brown Noise":
        acc = 0.0
        for i in range(num_samples):
            w = rng.uniform(-1.0, 1.0)
            acc = max(-1.0, min(1.0, 0.985 * acc + 0.055 * w))
            samples[i] = acc * 0.42

    elif mode == "Soft Rain":
        bed = 0.0
        drop_env = 0.0
        drop_phase = 0.0
        drop_freq = 1200.0
        for i in range(num_samples):
            w = rng.uniform(-1.0, 1.0)
            bed = 0.92 * bed + 0.08 * w
            if rng.random() < 0.0022:
                drop_env = rng.uniform(0.18, 0.45)
                drop_freq = rng.uniform(700.0, 1900.0)
                drop_phase = 0.0
            drop = drop_env * math.sin(drop_phase)
            drop_phase += 2.0 * math.pi * drop_freq / sample_rate
            drop_env *= 0.988
            samples[i] = (bed * 0.28) + (drop * 0.16)

    # Crossfade loop seam (first/last 5%) for click-free continuous looping
    xfade = min(num_samples // 10, int(0.10 * sample_rate))
    if xfade > 1:
        head_copy = samples[:xfade]
        for i in range(xfade):
            alpha = i / float(xfade)
            tail_idx = num_samples - xfade + i
            blended = (1.0 - alpha) * samples[tail_idx] + alpha * head_copy[i]
            samples[tail_idx] = blended
        # Ramp start smoothly from tail's end
        for i in range(xfade):
            alpha = 0.5 - 0.5 * math.cos(math.pi * i / float(xfade))
            samples[i] = alpha * samples[i] + (1.0 - alpha) * samples[num_samples - xfade + i]

    pcm = bytearray(num_samples * 2)
    for idx, val in enumerate(samples):
        clamped = max(-0.98, min(0.98, val))
        struct.pack_into("<h", pcm, idx * 2, int(clamped * 32767))
    return bytes(pcm)


class _LoopingPcmDevice(QIODevice):
    """In-memory circular QIODevice streaming PCM audio seamlessly."""

    def __init__(self, pcm_bytes: bytes, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._data = QByteArray(pcm_bytes)
        self._pos = 0

    def open(self, mode: QIODevice.OpenModeFlag) -> bool:  # noqa: A003
        self._pos = 0
        return super().open(mode)

    def readData(self, maxlen: int) -> bytes:  # noqa: N802
        total = self._data.size()
        if total == 0 or maxlen <= 0:
            return b""
        out = bytearray()
        raw = bytes(self._data)
        remaining = maxlen
        while remaining > 0:
            chunk = min(remaining, total - self._pos)
            out.extend(raw[self._pos : self._pos + chunk])
            self._pos = (self._pos + chunk) % total
            remaining -= chunk
        return bytes(out)

    def writeData(self, _data) -> int:  # noqa: N802
        return 0

    def isSequential(self) -> bool:  # noqa: N802
        return True

    def bytesAvailable(self) -> int:  # noqa: N802
        return self._data.size() + super().bytesAvailable()


class AmbientSoundEngine(QObject):
    """Lightweight procedural ambient noise player with smooth fades and headless safety."""

    def __init__(
        self,
        mode: str = "Off",
        volume: int = 35,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._mode: str = mode if mode in AMBIENT_MODES else "Off"
        self._volume: int = max(0, min(100, int(volume)))
        self._is_playing: bool = False
        self._current_gain: float = 0.0
        self._target_gain: float = 0.0

        self._pcm_cache: dict[str, bytes] = {}
        self._audio_sink = None
        self._io_device: Optional[_LoopingPcmDevice] = None
        self._audio_available: bool = self._probe_audio_available()

        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(30)
        self._fade_timer.timeout.connect(self._on_fade_step)

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def volume(self) -> int:
        return self._volume

    @property
    def is_playing(self) -> bool:
        return self._is_playing

    @property
    def current_gain(self) -> float:
        return self._current_gain

    @property
    def audio_available(self) -> bool:
        return self._audio_available

    def _probe_audio_available(self) -> bool:
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return False
        try:
            from PySide6.QtMultimedia import QMediaDevices

            dev = QMediaDevices.defaultAudioOutput()
            return not dev.isNull()
        except Exception as exc:
            logger.debug("QtMultimedia audio probe unavailable (%s); using silent fallback.", exc)
            return False

    def get_pcm_buffer(self, mode: str | None = None) -> bytes:
        """Return (and cache) procedural PCM loop bytes for `mode`."""
        target = mode or self._mode
        if target not in AMBIENT_MODES or target == "Off":
            return b""
        if target not in self._pcm_cache:
            self._pcm_cache[target] = synthesize_noise_pcm(target)
        return self._pcm_cache[target]

    def set_mode(self, mode: str) -> None:
        clean = mode if mode in AMBIENT_MODES else "Off"
        if clean == self._mode:
            return
        was_playing = self._is_playing
        self.stop_immediate()
        self._mode = clean
        if was_playing and self._mode != "Off":
            self.start()

    def set_volume(self, volume: int) -> None:
        self._volume = max(0, min(100, int(volume)))
        if self._is_playing:
            self._target_gain = self._volume / 100.0
            if not self._fade_timer.isActive():
                self._current_gain = self._target_gain
                self._apply_sink_volume(self._current_gain)

    def start(self) -> None:
        """Start (or fade in) the selected ambient soundscape."""
        if self._mode == "Off":
            self.stop_immediate()
            return
        pcm = self.get_pcm_buffer(self._mode)
        if not pcm:
            return
        self._is_playing = True
        self._target_gain = self._volume / 100.0

        if self._audio_available and self._audio_sink is None:
            self._start_qt_sink(pcm)

        self._fade_timer.start()

    def fade_out(self) -> None:
        """Smoothly fade out the ambient soundscape and stop cleanly."""
        if not self._is_playing and self._audio_sink is None:
            return
        self._target_gain = 0.0
        self._fade_timer.start()

    def stop_immediate(self) -> None:
        """Stop playback and release audio sink immediately."""
        self._fade_timer.stop()
        self._is_playing = False
        self._current_gain = 0.0
        self._target_gain = 0.0
        self._teardown_sink()

    def _start_qt_sink(self, pcm: bytes) -> None:
        try:
            from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

            device_info = QMediaDevices.defaultAudioOutput()
            if device_info.isNull():
                return
            fmt = QAudioFormat()
            fmt.setSampleRate(AMBIENT_SAMPLE_RATE)
            fmt.setChannelCount(1)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)

            sink = QAudioSink(device_info, fmt, self)
            sink.setVolume(0.0)
            io_dev = _LoopingPcmDevice(pcm, self)
            io_dev.open(QIODevice.OpenModeFlag.ReadOnly)
            sink.start(io_dev)

            self._audio_sink = sink
            self._io_device = io_dev
        except Exception as exc:
            logger.debug("Ambient audio start failed (%s); continuing silently.", exc)
            self._audio_available = False
            self._teardown_sink()

    def _teardown_sink(self) -> None:
        if self._audio_sink is not None:
            try:
                self._audio_sink.stop()
            except Exception:
                pass
            self._audio_sink.deleteLater()
            self._audio_sink = None
        if self._io_device is not None:
            try:
                self._io_device.close()
            except Exception:
                pass
            self._io_device.deleteLater()
            self._io_device = None

    def _apply_sink_volume(self, gain: float) -> None:
        if self._audio_sink is not None:
            try:
                self._audio_sink.setVolume(max(0.0, min(1.0, gain)))
            except Exception:
                pass

    def _on_fade_step(self) -> None:
        step = 0.08
        if self._current_gain < self._target_gain:
            self._current_gain = min(self._target_gain, self._current_gain + step)
            self._apply_sink_volume(self._current_gain)
            if self._current_gain >= self._target_gain:
                self._fade_timer.stop()
        elif self._current_gain > self._target_gain:
            self._current_gain = max(self._target_gain, self._current_gain - step)
            self._apply_sink_volume(self._current_gain)
            if self._current_gain <= 0.0:
                self.stop_immediate()
        else:
            self._fade_timer.stop()
