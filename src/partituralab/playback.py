"""Linha do tempo de reprodução: MusicXML -> sons (em segundos) e notas para destacar.

Lê o MusicXML direto (ElementTree), como ``editing.py``, para manter o ``id``
de cada ``<note>``: é ele que liga o som à nota desenhada pelo Verovio.

- Ritornelos (``<repeat>``) e casas de 1ª/2ª vez (``<ending>``) são desdobrados.
- Notas ligadas (``<tie>``) viram um som só; cada nota escrita continua
  sendo destacada no seu próprio tempo.
- Os compassos das partes começam juntos: a duração de cada compasso é a da
  parte mais longa nele, para um erro de leitura numa voz não desalinhar as outras.
- Andamento: ``<sound tempo>`` ou ``<metronome>``; sem nenhum, ``DEFAULT_BPM``.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_BPM = 100.0  # semínimas por minuto quando a partitura não diz
_STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_UNIT_QUARTERS = {
    "whole": 4.0, "half": 2.0, "quarter": 1.0, "eighth": 0.5, "16th": 0.25, "32nd": 0.125,
}
_MAX_MEASURES = 5000  # trava contra ritornelos malformados


@dataclass(frozen=True)
class Sound:
    """Um som a tocar (notas ligadas já somadas)."""

    start: float  # segundos
    end: float
    midi: int
    part: int  # índice da parte (0 = primeira)
    start_q: float = 0.0  # o mesmo em semínimas, com ritornelos desdobrados (para MIDI)
    end_q: float = 0.0


@dataclass(frozen=True)
class Mark:
    """Uma nota escrita, para destacar no desenho enquanto soa."""

    start: float
    end: float
    note_id: str
    part: int


@dataclass
class Timeline:
    sounds: list[Sound] = field(default_factory=list)
    marks: list[Mark] = field(default_factory=list)  # em ordem de início
    duration: float = 0.0
    part_names: list[str] = field(default_factory=list)
    tempos: list[tuple[float, float]] = field(default_factory=list)  # (semínima, bpm já com a velocidade)

    def active(self, seconds: float, parts: set[int] | None = None) -> list[str]:
        """Ids das notas soando no instante ``seconds`` (só das ``parts``, se dadas)."""
        return [
            m.note_id for m in self.marks
            if m.start <= seconds < m.end and (parts is None or m.part in parts)
        ]

    def start_of(self, note_id: str) -> float | None:
        """Primeiro instante em que a nota soa (para tocar a partir dela)."""
        return next((m.start for m in self.marks if m.note_id == note_id), None)


@dataclass
class _Note:
    offset: float  # semínimas desde o início do compasso
    duration: float
    midi: int | None  # None = pausa
    note_id: str | None
    tie_start: bool
    tie_stop: bool


@dataclass
class _Measure:
    notes: list[_Note] = field(default_factory=list)
    tempos: list[tuple[float, float]] = field(default_factory=list)  # (offset, bpm em semínimas)
    length: float = 0.0
    forward: bool = False
    backward: int = 0  # vezes que o trecho toca (0 = sem ritornelo)
    ending: frozenset[int] | None = None


def build_timeline(musicxml: str | Path, speed: float = 1.0) -> Timeline:
    """Monta a linha do tempo; ``speed`` multiplica o andamento (1.0 = escrito)."""
    root = ET.parse(musicxml).getroot()
    parts = [_read_part(p) for p in root.findall("part")]
    names = _part_names(root)
    if not parts or not parts[0]:
        return Timeline(part_names=names)

    order = play_order(parts[0])
    # posição (semínimas) do início de cada compasso tocado
    starts, position = [], 0.0
    for index in order:
        starts.append(position)
        position += max((p[index].length for p in parts if index < len(p)), default=0.0)
    total = position

    tempos = sorted(
        (starts[k] + offset, bpm)
        for p in parts
        for k, index in enumerate(order)
        if index < len(p)
        for offset, bpm in p[index].tempos
    )
    clock = _Clock(tempos, speed)

    timeline = Timeline(
        duration=clock.seconds(total),
        part_names=names,
        tempos=[(q, bpm * speed) for q, bpm in zip(clock.quarters, clock.bpms)],
    )
    sounds: list[list] = []  # [início, fim, midi, parte, início_q, fim_q]; o fim cresce com as ligaduras
    for part_index, part in enumerate(parts):
        open_ties: dict[int, list] = {}  # midi -> som ligado em curso
        for k, index in enumerate(order):
            if index >= len(part):
                continue
            for note in part[index].notes:
                begin_q = starts[k] + note.offset
                begin, end = clock.seconds(begin_q), clock.seconds(begin_q + note.duration)
                if note.midi is None or end <= begin:
                    continue
                if note.note_id:
                    timeline.marks.append(Mark(begin, end, note.note_id, part_index))
                held = open_ties.get(note.midi) if note.tie_stop else None
                if held is not None and abs(held[1] - begin) < 1e-6:
                    held[1], held[5] = end, begin_q + note.duration
                else:
                    held = [begin, end, note.midi, part_index, begin_q, begin_q + note.duration]
                    sounds.append(held)
                if note.tie_start:
                    open_ties[note.midi] = held
                else:
                    open_ties.pop(note.midi, None)
    timeline.sounds = [Sound(*s) for s in sorted(sounds, key=lambda s: (s[0], s[3], s[2]))]
    timeline.marks.sort(key=lambda m: (m.start, m.part))
    return timeline


def play_order(measures: list[_Measure]) -> list[int]:
    """Índices dos compassos na ordem tocada, com ritornelos e casas desdobrados."""
    order: list[int] = []
    taken: dict[int, int] = {}  # ritornelo final -> vezes que já voltou
    start, turn, i = 0, 1, 0
    while i < len(measures) and len(order) < _MAX_MEASURES:
        measure = measures[i]
        if measure.forward and turn == 1:
            start = i
        if measure.ending is not None and turn not in measure.ending:
            i += 1
            continue
        order.append(i)
        if measure.backward and taken.get(i, 0) < measure.backward - 1:
            taken[i] = taken.get(i, 0) + 1
            turn += 1
            i = start
            continue
        if measure.backward:
            start, turn = i + 1, 1
        i += 1
    return order


class _Clock:
    """Converte semínimas em segundos seguindo as mudanças de andamento."""

    def __init__(self, tempos: list[tuple[float, float]], speed: float):
        points = [(0.0, DEFAULT_BPM)] + [(q, bpm) for q, bpm in tempos if bpm > 0]
        if len(points) > 1 and points[1][0] == 0.0:
            points.pop(0)  # o andamento do início substitui o padrão
        self.quarters, self.bpms, self.elapsed = [], [], []
        seconds = 0.0
        for q, bpm in points:
            if self.quarters:
                seconds += (q - self.quarters[-1]) * 60.0 / (self.bpms[-1] * speed)
            self.quarters.append(q)
            self.bpms.append(bpm)
            self.elapsed.append(seconds)
        self.speed = speed

    def seconds(self, quarters: float) -> float:
        k = max(bisect_right(self.quarters, quarters) - 1, 0)
        return self.elapsed[k] + (quarters - self.quarters[k]) * 60.0 / (self.bpms[k] * self.speed)


def _part_names(root: ET.Element) -> list[str]:
    names = {}
    for score_part in root.iter("score-part"):
        names[score_part.get("id")] = (score_part.findtext("part-name") or "").strip()
    return [names.get(p.get("id")) or f"Parte {n}" for n, p in enumerate(root.findall("part"), start=1)]


def _read_part(part: ET.Element) -> list[_Measure]:
    measures: list[_Measure] = []
    divisions = 1.0
    transpose = 0
    ending: frozenset[int] | None = None
    for element in part.findall("measure"):
        measure = _Measure()
        cursor = 0.0
        last_start = 0.0
        for child in element:
            tag = child.tag
            if tag == "attributes":
                divisions = float(child.findtext("divisions") or divisions)
                if (shift := child.find("transpose")) is not None:
                    transpose = int(float(shift.findtext("chromatic") or 0))
                    transpose += 12 * int(float(shift.findtext("octave-change") or 0))
            elif tag == "note":
                if child.find("grace") is not None or child.find("cue") is not None:
                    continue
                length = float(child.findtext("duration") or 0) / divisions
                if child.find("chord") is not None:
                    begin = last_start
                else:
                    begin = last_start = cursor
                    cursor += length
                ties = {t.get("type") for t in child.findall("tie")}
                measure.notes.append(
                    _Note(begin, length, _midi(child, transpose), child.get("id"),
                          "start" in ties, "stop" in ties)
                )
            elif tag == "backup":
                cursor -= float(child.findtext("duration") or 0) / divisions
            elif tag == "forward":
                cursor += float(child.findtext("duration") or 0) / divisions
            elif tag in ("direction", "sound"):
                if (bpm := _tempo(child)) is not None:
                    measure.tempos.append((cursor, bpm))
            elif tag == "barline":
                if (repeat := child.find("repeat")) is not None:
                    if repeat.get("direction") == "forward":
                        measure.forward = True
                    else:
                        measure.backward = int(repeat.get("times") or 2)
                if (mark := child.find("ending")) is not None:
                    if mark.get("type") == "start":
                        ending = _ending_numbers(mark.get("number", ""))
                    measure.ending = ending
                    if mark.get("type") in ("stop", "discontinue"):
                        ending = None
            measure.length = max(measure.length, cursor)
        if measure.ending is None and ending is not None:
            measure.ending = ending
        measures.append(measure)
    return measures


def _midi(note: ET.Element, transpose: int) -> int | None:
    pitch = note.find("pitch")
    if note.find("rest") is not None or pitch is None:
        return None
    step = pitch.findtext("step", "C")
    alter = round(float(pitch.findtext("alter") or 0))
    octave = int(pitch.findtext("octave") or 4)
    return 12 * (octave + 1) + _STEPS.get(step, 0) + alter + transpose


def _tempo(element: ET.Element) -> float | None:
    """Andamento em semínimas por minuto de um ``<direction>`` ou ``<sound>``."""
    sound = element if element.tag == "sound" else element.find("sound")
    if sound is not None and sound.get("tempo"):
        return float(sound.get("tempo"))
    metronome = element.find(".//metronome")
    if metronome is None or not metronome.findtext("per-minute"):
        return None
    try:
        per_minute = float(metronome.findtext("per-minute"))
    except ValueError:
        return None
    unit = _UNIT_QUARTERS.get(metronome.findtext("beat-unit") or "quarter", 1.0)
    if metronome.find("beat-unit-dot") is not None:
        unit *= 1.5
    return per_minute * unit


def _ending_numbers(text: str) -> frozenset[int]:
    numbers = {int(n) for n in text.replace(",", " ").split() if n.strip().isdigit()}
    return frozenset(numbers or {1})
