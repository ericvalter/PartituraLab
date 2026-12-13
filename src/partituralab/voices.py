"""Separa as vozes de um coral SATB escrito em duas pautas.

Hinários escrevem soprano e contralto na pauta de sol e tenor e baixo na de
fá, muitas vezes como acordes de duas notas com uma haste só. O homr devolve
exatamente isso: duas partes com acordes. Aqui cada pauta vira duas partes
(a nota de cima e a de baixo), resultando em quatro partes nomeadas.

Regras da separação, compasso a compasso e por pauta:

- As notas de todas as vozes do motor são agrupadas pelo instante de início.
- Em cada instante, as vozes livres (que não estão segurando uma nota longa)
  recebem as notas: a mais aguda vai para a voz de cima. Em uníssono, a
  voz 1 do motor (haste para cima) fica com a voz de cima.
- Uma nota sozinha com as duas vozes livres é uníssono: vai para as duas.
- Se sobrarem notas (mais notas do que vozes livres), o compasso não é
  separado: o conteúdo inteiro vai para a voz de cima e a de baixo fica com
  pausa. O número do compasso volta em ``SatbSplit.unsplit_measures`` para
  conferência manual. Nenhuma nota é descartada.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from fractions import Fraction

from music21 import chord, clef, instrument, note, stream

SATB_NAMES = (("Soprano", "Contralto"), ("Tenor", "Baixo"))
SATB_INSTRUMENTS = (
    (instrument.Soprano, instrument.Alto),
    (instrument.Tenor, instrument.Bass),
)


@dataclass
class SatbSplit:
    score: stream.Score
    unsplit_measures: list[tuple[str, int]] = field(default_factory=list)  # (pauta, compasso)


@dataclass
class _Note:
    pitch: object  # music21.pitch.Pitch
    onset: Fraction
    length: Fraction
    source_voice: int
    tie: object | None


def looks_like_satb(score: stream.Score) -> bool:
    """Duas pautas (sol em cima, fá embaixo) com quase sempre 1 ou 2 notas soando.

    Distingue um coral de um piano, que tem acordes de 3+ notas com frequência.
    """
    staves = list(score.parts)
    if len(staves) != 2:
        return False
    first_clefs = [_first_clef(p) for p in staves]
    if not (isinstance(first_clefs[0], clef.TrebleClef) and isinstance(first_clefs[1], clef.BassClef)):
        return False
    for staff in staves:
        counts = [len(group) for m in staff.getElementsByClass(stream.Measure) for group in _onsets(m).values()]
        if not counts:
            return False
        two = sum(c == 2 for c in counts) / len(counts)
        many = sum(c > 2 for c in counts) / len(counts)
        if two < 0.5 or many > 0.1:
            return False
    return True


def split_satb(score: stream.Score) -> SatbSplit:
    """Devolve uma nova partitura com quatro partes: Soprano, Contralto, Tenor, Baixo."""
    result = SatbSplit(stream.Score())
    if score.metadata is not None:
        result.score.metadata = copy.deepcopy(score.metadata)
    for staff, names, instruments in zip(score.parts, SATB_NAMES, SATB_INSTRUMENTS):
        upper, lower = (stream.Part(id=n) for n in names)
        for part, name, inst in zip((upper, lower), names, instruments):
            part.partName = name
            part.insert(0, inst())
        for measure in staff.getElementsByClass(stream.Measure):
            up, low, ok = _split_measure(measure)
            if not ok:
                result.unsplit_measures.append((names[0] + "/" + names[1], measure.number))
            upper.append(up)
            lower.append(low)
        result.score.insert(0, upper)
        result.score.insert(0, lower)
    return result


def _split_measure(measure: stream.Measure) -> tuple[stream.Measure, stream.Measure, bool]:
    length = Fraction(measure.barDuration.quarterLength).limit_denominator(64)
    groups = _onsets(measure)
    lines: list[list[_Note]] = [[], []]  # voz de cima, voz de baixo
    busy_until = [Fraction(0), Fraction(0)]
    ok = True
    for onset in sorted(groups):
        notes = sorted(groups[onset], key=lambda n: (-n.pitch.ps, n.source_voice))
        free = [v for v in (0, 1) if busy_until[v] <= onset]
        if len(notes) == 1 and len(free) == 2:
            targets = [[0, 1]]  # uníssono: as duas vozes cantam a mesma nota
        elif len(notes) == len(free):
            targets = [[v] for v in free]
        else:
            ok = False
            break
        for n, voices in zip(notes, targets):
            for v in voices:
                lines[v].append(n)
                busy_until[v] = onset + n.length
    if not ok:
        return copy.deepcopy(measure), _measure_like(measure, [], length), False
    return _measure_like(measure, lines[0], length), _measure_like(measure, lines[1], length), True


def _onsets(measure: stream.Measure) -> dict[Fraction, list[_Note]]:
    """Notas do compasso agrupadas pelo início (todas as vozes do motor juntas)."""
    groups: dict[Fraction, list[_Note]] = {}
    containers = list(measure.voices) or [measure]
    for number, container in enumerate(containers, start=1):
        for element in container.notes:
            if element.duration.isGrace:
                continue
            onset = Fraction(element.offset).limit_denominator(64)
            length = Fraction(element.quarterLength).limit_denominator(64)
            pitches = element.pitches if isinstance(element, chord.Chord) else (element.pitch,)
            for p in pitches:
                groups.setdefault(onset, []).append(
                    _Note(copy.deepcopy(p), onset, length, number, copy.deepcopy(element.tie))
                )
    return groups


def _measure_like(source: stream.Measure, notes: list[_Note], length: Fraction) -> stream.Measure:
    """Compasso novo com os atributos de ``source`` e as notas dadas (pausas nos buracos)."""
    m = _empty_measure(source)
    cursor = Fraction(0)
    for n in sorted(notes, key=lambda n: n.onset):
        if n.onset > cursor:
            m.insert(float(cursor), note.Rest(quarterLength=float(n.onset - cursor)))
        new = note.Note(n.pitch, quarterLength=float(n.length))
        if n.tie is not None:
            new.tie = n.tie
        m.insert(float(n.onset), new)
        cursor = n.onset + n.length
    if cursor < length:
        m.insert(float(cursor), note.Rest(quarterLength=float(length - cursor)))
    return m


def _empty_measure(source: stream.Measure) -> stream.Measure:
    m = stream.Measure(number=source.number)
    for cls in ("Clef", "KeySignature", "TimeSignature"):
        for element in source.getElementsByClass(cls):
            if element.offset == 0:
                m.insert(0, copy.deepcopy(element))
    for mark in source.recurse().getElementsByClass("MetronomeMark"):
        m.insert(float(mark.offset), copy.deepcopy(mark))
    if source.rightBarline is not None:
        m.rightBarline = copy.deepcopy(source.rightBarline)
    return m


def _first_clef(part: stream.Part):
    found = part.recurse().getElementsByClass(clef.Clef)
    return found.first() if found else None
