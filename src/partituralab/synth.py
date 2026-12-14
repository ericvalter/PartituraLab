"""Sintetizador simples (numpy): ``Timeline`` -> áudio PCM.

Cada instrumento é uma soma de harmônicos com envelope (ataque, queda,
soltura) e, em alguns, vibrato. Não depende de SoundFont nem de DLL
(FluidSynth não tem wheel para Windows), então roda igual em qualquer PC.
"""

from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .playback import Timeline

DEFAULT_RATE = 44100
PEAK = 0.8  # volume final (fração do máximo) depois de normalizar


@dataclass(frozen=True)
class Instrument:
    harmonics: tuple[float, ...]  # amplitude do 1º, 2º, 3º... harmônico
    attack: float  # segundos
    release: float  # segundos
    decay: float | None = None  # constante de queda (s) a 440 Hz; None = som sustentado
    vibrato: float = 0.0  # profundidade (fração da frequência)
    bright_decay: float = 0.0  # harmônicos altos somem mais rápido (piano)
    formants: tuple[tuple[float, float, float], ...] = ()  # (Hz, largura, ganho): vogal cantada


INSTRUMENTS: dict[str, Instrument] = {
    "Piano": Instrument((1, 0.55, 0.3, 0.18, 0.1, 0.06, 0.03), 0.004, 0.12, decay=1.1, bright_decay=1.5),
    "Órgão": Instrument((1, 0.7, 0, 0.45, 0, 0.25, 0, 0.15), 0.02, 0.06),
    "Cordas": Instrument(tuple(1 / k for k in range(1, 13)), 0.09, 0.18, vibrato=0.004),
    "Flauta": Instrument((1, 0.12, 0.05, 0.02), 0.05, 0.08, vibrato=0.003),
    "Coro (aah)": Instrument(
        tuple(1 / k for k in range(1, 25)), 0.12, 0.2, vibrato=0.006,
        formants=((700, 250, 1.0), (1200, 300, 0.6), (2600, 400, 0.15)),  # vogal "a"
    ),
}
DEFAULT_INSTRUMENT = "Piano"


@dataclass(frozen=True)
class VoiceMix:
    """Como tocar uma parte: instrumento, volume (0 a 1) e se toca."""

    instrument: str = DEFAULT_INSTRUMENT
    volume: float = 1.0
    enabled: bool = True


#: Um instrumento para todas as partes, ou uma regulagem por parte ({índice: VoiceMix});
#: parte que não está no dicionário toca com o padrão.
Mix = str | dict[int, VoiceMix]


def voice_mix(mix: Mix, part: int) -> VoiceMix:
    if isinstance(mix, str):
        return VoiceMix(mix)
    return mix.get(part, VoiceMix())


def render(timeline: Timeline, mix: Mix = DEFAULT_INSTRUMENT, rate: int = DEFAULT_RATE) -> np.ndarray:
    """Áudio mono em float32 (-1..1), já normalizado."""
    return Mixer(timeline, rate).samples(mix)


class Mixer:
    """Sintetiza cada parte uma vez por instrumento e mistura com os volumes.

    Mudar volume, ligar/desligar ou destacar uma voz só refaz a soma (milissegundos);
    trocar o instrumento de uma voz refaz só aquela parte.
    """

    def __init__(self, timeline: Timeline, rate: int = DEFAULT_RATE):
        self.timeline = timeline
        self.rate = rate
        tail = max(i.release for i in INSTRUMENTS.values())
        self.length = int((timeline.duration + tail) * rate) + 1
        self._stems: dict[tuple[int, str], np.ndarray] = {}

    def stem(self, part: int, instrument: str) -> np.ndarray:
        """A parte sozinha, no volume cheio e sem normalizar (guardada para reusar)."""
        if instrument not in INSTRUMENTS:
            instrument = DEFAULT_INSTRUMENT
        key = (part, instrument)
        if key not in self._stems:
            out = np.zeros(self.length, dtype=np.float32)
            spec = INSTRUMENTS[instrument]
            for sound in self.timeline.sounds:
                if sound.part != part:
                    continue
                tone = _tone(spec, sound.midi, sound.end - sound.start, self.rate)
                begin = int(sound.start * self.rate)
                end = min(begin + len(tone), self.length)
                out[begin:end] += tone[: end - begin]
            self._stems[key] = out
        return self._stems[key]

    def samples(self, mix: Mix) -> np.ndarray:
        out = np.zeros(self.length, dtype=np.float32)
        for part in range(_part_count(self.timeline)):
            voice = voice_mix(mix, part)
            if voice.enabled and voice.volume > 0:
                out += self.stem(part, voice.instrument) * np.float32(voice.volume)
        peak = float(np.max(np.abs(out))) if len(out) else 0.0
        if peak > 0:
            out *= PEAK / peak
        return out


def _part_count(timeline: Timeline) -> int:
    return max(len(timeline.part_names), max((s.part + 1 for s in timeline.sounds), default=0))


def _tone(instrument: Instrument, midi: int, duration: float, rate: int) -> np.ndarray:
    freq = 440.0 * 2 ** ((midi - 69) / 12)
    held = max(duration - 0.01, 0.02)  # um respiro entre notas repetidas
    t = np.arange(int((held + instrument.release) * rate), dtype=np.float32) / rate
    if instrument.vibrato:
        rate_hz = 5.5
        phase = 2 * np.pi * freq * (t - instrument.vibrato / (2 * np.pi * rate_hz) * np.cos(2 * np.pi * rate_hz * t))
    else:
        phase = 2 * np.pi * freq * t
    amps = [_formant_gain(instrument, k * freq) * a for k, a in enumerate(instrument.harmonics, start=1)]
    wave_ = np.zeros_like(t)
    for k, amp in enumerate(amps, start=1):
        if amp == 0 or k * freq >= rate / 2.2:  # acima de Nyquist: some (evita chiado)
            continue
        partial = amp * np.sin(k * phase)
        if instrument.bright_decay:
            partial *= np.exp(-t * instrument.bright_decay * (k - 1) / 2)
        wave_ += partial
    wave_ /= sum(amps) or 1.0

    env = np.ones_like(t)
    attack = max(int(instrument.attack * rate), 1)
    env[:attack] = np.linspace(0, 1, attack, endpoint=False)
    if instrument.decay:  # notas graves duram mais, como num piano
        env *= np.exp(-t / (instrument.decay * (440 / freq) ** 0.35))
    end_held = int(held * rate)
    if end_held < len(t):
        level = env[end_held - 1] if end_held else 0.0
        fade = np.linspace(1, 0, len(t) - end_held)
        env[end_held:] = level * fade * (fade if instrument.decay else 1)
    # equilibra graves e agudos (agudos soam mais fortes ao ouvido)
    loudness = (440 / freq) ** 0.2
    return (wave_ * env * 0.3 * loudness).astype(np.float32)


def _formant_gain(instrument: Instrument, freq: float) -> float:
    if not instrument.formants:
        return 1.0
    return 0.1 + sum(g * np.exp(-(((freq - f) / w) ** 2)) for f, w, g in instrument.formants)


def to_pcm16(samples: np.ndarray, channels: int = 1) -> bytes:
    """Float -1..1 -> bytes PCM 16 bits (intercalado se ``channels`` > 1)."""
    data = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    if channels > 1:
        data = np.repeat(data, channels)
    return data.tobytes()


def write_wav(path: str | Path, samples: np.ndarray, rate: int = DEFAULT_RATE) -> None:
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(to_pcm16(samples))
