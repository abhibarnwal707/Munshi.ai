"""Construction-site noise: self-generated (no licensing issues) + optional real recordings in eval/noise/raw/*.wav.

Synthetic layers (16 kHz): diesel/mixer rumble (brown noise + 30 Hz engine hum), jackhammer (impulse trains at
~14 Hz in multi-second bursts), angle grinder (narrow-band whine around 3 kHz with wobble), reversing beeper
(1 kHz, 0.5 s on/off), crowd/shouting (band-limited babble-like noise). See eval/noise/LICENSES.md.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 16000
RAW = Path(__file__).parent / "noise" / "raw"


def _bandpass(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    f = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1 / SR)
    f[(freqs < lo) | (freqs > hi)] = 0
    return np.fft.irfft(f, n=len(x))


def synth_site_noise(seconds: float = 120.0, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    brown = np.cumsum(rng.standard_normal(n))
    brown = brown - np.convolve(brown, np.ones(4000) / 4000, mode="same")  # remove drift
    rumble = brown / (np.abs(brown).max() + 1e-9) * 0.5 + 0.15 * np.sin(2 * np.pi * 31 * t) * (1 + 0.3 * np.sin(2 * np.pi * 0.2 * t))
    # jackhammer bursts
    jack = np.zeros(n)
    i = 0
    while i < n:
        on = int(rng.uniform(1.5, 4.0) * SR)
        gate = (np.sin(2 * np.pi * 14 * np.arange(min(on, n - i)) / SR) > 0.3).astype(float)
        jack[i:i + len(gate)] = gate * rng.standard_normal(len(gate))
        i += on + int(rng.uniform(1.0, 4.0) * SR)
    jack = _bandpass(jack, 300, 2500) * 1.2
    # grinder
    grind = _bandpass(rng.standard_normal(n), 2600, 3800) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.7 * t))
    grind *= (np.sin(2 * np.pi * 0.05 * t + rng.uniform(0, 6)) > 0).astype(float) * 1.5
    # beeper
    beep = 0.25 * np.sin(2 * np.pi * 1050 * t) * ((t % 1.0) < 0.5) * ((t % 20) < 6)
    # crowd / shouting (band-limited noise with syllable-rate modulation)
    crowd = _bandpass(rng.standard_normal(n), 250, 3000) * (0.5 + 0.5 * np.abs(np.sin(2 * np.pi * 3.3 * t)))
    mix = rumble + jack + grind + beep + 0.5 * crowd
    return (mix / (np.sqrt(np.mean(mix ** 2)) + 1e-9)).astype(np.float32)  # unit RMS


def load_bank(seconds: float = 120.0) -> np.ndarray:
    """Synthetic noise plus any real recordings dropped into eval/noise/raw (16 kHz mono WAV)."""
    parts = [synth_site_noise(seconds, 0)]
    for p in sorted(RAW.glob("*.wav")) if RAW.exists() else []:
        x = read_wav(p)
        parts.append(x / (np.sqrt(np.mean(x ** 2)) + 1e-9))
    return np.concatenate(parts).astype(np.float32)


def read_wav(p: Path) -> np.ndarray:
    with wave.open(str(p)) as w:
        assert w.getsampwidth() == 2, p
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        if w.getnchannels() > 1:
            data = data.reshape(-1, w.getnchannels()).mean(axis=1)
        if w.getframerate() != SR:
            idx = np.linspace(0, len(data) - 1, int(len(data) * SR / w.getframerate()))
            data = np.interp(idx, np.arange(len(data)), data).astype(np.float32)
    return data


def speech_rms(x: np.ndarray) -> float:
    """RMS over active speech frames only (frames above -40 dB of the peak frame), so SNR is about the voice."""
    fr = 320
    frames = x[: len(x) // fr * fr].reshape(-1, fr)
    e = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    active = e[e > e.max() * 0.01]
    return float(np.sqrt((active ** 2).mean())) if len(active) else float(e.mean())


class NoiseSource:
    """Endless noise at a fixed absolute level (continues after the speech, like a real site)."""

    def __init__(self, bank: np.ndarray, level_rms: float, seed: int) -> None:
        self.bank, self.level = bank, level_rms
        self.pos = int(np.random.default_rng(seed).integers(0, len(bank)))

    def take(self, n: int) -> np.ndarray:
        out = np.empty(n, dtype=np.float32)
        k = 0
        while k < n:
            m = min(n - k, len(self.bank) - self.pos)
            out[k:k + m] = self.bank[self.pos:self.pos + m]
            k += m
            self.pos = (self.pos + m) % len(self.bank)
        return out * self.level


class SumSource:
    """Site noise plus a competing talker (NEXT_PHASE 2.2.2): both keep playing after the speech."""

    def __init__(self, *sources: NoiseSource) -> None:
        self.sources = sources

    def take(self, n: int) -> np.ndarray:
        out = np.zeros(n, dtype=np.float32)
        for s in self.sources:
            out += s.take(n)
        return out


def talker_bank(clips: list[np.ndarray], sr: int = 16000) -> np.ndarray:
    """Another person speaking other numbers: clips joined with short pauses, unit RMS over active speech."""
    gap = np.zeros(int(0.4 * sr), dtype=np.float32)
    x = np.concatenate([c for clip in clips for c in (clip, gap)]).astype(np.float32)
    return x / max(speech_rms(x), 1e-6)


def mix_at_snr(speech: np.ndarray, src: NoiseSource | None) -> np.ndarray:
    if src is None:
        return speech
    return np.clip(speech + src.take(len(speech)), -1, 1)


def noise_level_for(speech: np.ndarray, snr_db: float | None) -> float:
    if snr_db is None:
        return 0.0
    return speech_rms(speech) / (10 ** (snr_db / 20))


def to_pcm16(x: np.ndarray) -> bytes:
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
