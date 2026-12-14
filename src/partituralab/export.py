"""Salvar o que o app toca: WAV, MP3 (lameenc) ou MIDI (escrito à mão, sem dependência).

O MIDI sai da mesma ``Timeline`` que o app toca, com uma trilha por parte,
o programa General MIDI do instrumento escolhido e o volume de cada voz na
força (velocity) das notas. Partes desligadas no mixer ficam de fora.
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

from .playback import Timeline
from .synth import DEFAULT_RATE, Mix, render, to_pcm16, voice_mix, write_wav

FORMATS = {".wav": "WAV", ".mp3": "MP3", ".mid": "MIDI", ".midi": "MIDI"}
TICKS_PER_QUARTER = 480
#: Programa General MIDI (0 a 127) de cada instrumento do sintetizador.
GM_PROGRAMS = {"Piano": 0, "Órgão": 19, "Cordas": 48, "Flauta": 73, "Coro (aah)": 52}
MAX_VELOCITY = 110
MP3_BITRATE = 192


def save(path: str | Path, timeline: Timeline, mix: Mix, rate: int = DEFAULT_RATE) -> Path:
    """Grava no formato dado pela extensão (.wav, .mp3, .mid)."""
    path = Path(path)
    kind = FORMATS.get(path.suffix.lower())
    if kind is None:
        raise ValueError(f"Formato não suportado: {path.suffix or '(sem extensão)'}. Use .wav, .mp3 ou .mid.")
    if kind == "MIDI":
        write_midi(path, timeline, mix)
    elif kind == "MP3":
        write_mp3(path, render(timeline, mix, rate), rate)
    else:
        write_wav(path, render(timeline, mix, rate), rate)
    return path


def write_mp3(path: str | Path, samples: np.ndarray, rate: int = DEFAULT_RATE) -> None:
    try:
        import lameenc
    except ImportError as exc:  # vem com o extra [app]
        raise RuntimeError("Para salvar em MP3 instale o lameenc: pip install lameenc") from exc
    encoder = lameenc.Encoder()
    encoder.set_bit_rate(MP3_BITRATE)
    encoder.set_in_sample_rate(rate)
    encoder.set_channels(1)
    encoder.set_quality(2)  # 2 = alta qualidade
    data = encoder.encode(to_pcm16(samples)) + encoder.flush()
    Path(path).write_bytes(bytes(data))


def write_midi(path: str | Path, timeline: Timeline, mix: Mix) -> None:
    """MIDI tipo 1: trilha 0 com os andamentos, depois uma trilha por parte tocada."""
    tracks = [_tempo_track(timeline)]
    channel = 0
    for part, name in enumerate(timeline.part_names):
        voice = voice_mix(mix, part)
        sounds = [s for s in timeline.sounds if s.part == part]
        if not voice.enabled or voice.volume <= 0 or not sounds:
            continue
        velocity = max(1, min(127, round(MAX_VELOCITY * voice.volume)))
        program = GM_PROGRAMS.get(voice.instrument, 0)
        events = [(0, _meta(0x03, name.encode("utf-8"))), (0, bytes([0xC0 | channel, program]))]
        for s in sounds:
            events.append((_ticks(s.start_q), bytes([0x90 | channel, s.midi, velocity])))
            events.append((_ticks(s.end_q), bytes([0x80 | channel, s.midi, 0])))
        tracks.append(_track(events))
        channel += 1
        if channel == 9:  # canal 10 é percussão no General MIDI
            channel += 1
        channel = min(channel, 15)
    header = b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks), TICKS_PER_QUARTER)
    Path(path).write_bytes(header + b"".join(tracks))


def _tempo_track(timeline: Timeline) -> bytes:
    events = []
    for quarter, bpm in timeline.tempos or [(0.0, 120.0)]:
        micro = round(60_000_000 / bpm)
        events.append((_ticks(quarter), _meta(0x51, micro.to_bytes(3, "big"))))
    return _track(events)


def _ticks(quarters: float) -> int:
    return max(0, round(quarters * TICKS_PER_QUARTER))


def _meta(kind: int, data: bytes) -> bytes:
    return bytes([0xFF, kind]) + _varlen(len(data)) + data


def _track(events: list[tuple[int, bytes]]) -> bytes:
    # no mesmo instante, "soltar nota" (0x80) antes de "tocar" (0x90): notas repetidas não se cortam
    events = sorted(events, key=lambda e: (e[0], 0 if e[1][0] & 0xF0 == 0x80 else 1))
    body, last = bytearray(), 0
    for tick, data in events:
        body += _varlen(tick - last) + data
        last = tick
    body += _varlen(0) + _meta(0x2F, b"")
    return b"MTrk" + struct.pack(">I", len(body)) + bytes(body)


def _varlen(value: int) -> bytes:
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.append(0x80 | (value & 0x7F))
        value >>= 7
    return bytes(reversed(out))
