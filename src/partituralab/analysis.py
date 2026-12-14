"""Análise: extrai os parâmetros musicais de um MusicXML com music21."""

from __future__ import annotations

from pathlib import Path

from music21 import chord, converter, harmony, key, meter, note, stream, tempo

from .chords import from_figure
from .model import ChordSymbolMark, Event, KeyChange, PartSummary, ScoreSummary, TempoChange, TimeChange


def load_score(path: str | Path) -> stream.Score:
    # forceSource: não usar o cache (pickle) do music21, que pode trazer uma versão antiga do arquivo.
    parsed = converter.parse(str(path), forceSource=True)
    if isinstance(parsed, stream.Score):
        return parsed
    score = stream.Score()
    score.insert(0, parsed)
    return score


def summarize(score: stream.Score, estimate_key: bool = True) -> ScoreSummary:
    """Gera o resumo musical (instrumentos, armaduras, compassos, eventos)."""
    parts = [_summarize_part(staves, i) for i, staves in enumerate(_logical_parts(score), start=1)]

    first_part = score.parts[0] if score.parts else score
    key_changes = _dedupe(
        KeyChange(_measure_of(k), k.sharps, getattr(k, "mode", None) if isinstance(k, key.Key) else None)
        for k in first_part.recurse().getElementsByClass(key.KeySignature)
    )
    time_changes = _dedupe(
        TimeChange(_measure_of(t), t.ratioString)
        for t in first_part.recurse().getElementsByClass(meter.TimeSignature)
    )
    tempo_changes = [
        # music21 inventa um texto ("moderate") quando só há o número; ignoramos esse texto.
        TempoChange(_measure_of(t), float(t.number) if t.number else None, None if t.textImplicit else t.text)
        for t in score.recurse().getElementsByClass(tempo.MetronomeMark)
    ]

    estimated = None
    if estimate_key and any(p.events for p in parts):
        try:
            k = score.analyze("key")
            estimated = f"{k.tonic.name} {k.mode}"
        except Exception:  # análise pode falhar em partituras muito curtas
            estimated = None

    chords = [_chord_mark(c) for c in first_part.recurse().getElementsByClass(harmony.ChordSymbol)]
    return ScoreSummary(parts, key_changes, time_changes, tempo_changes, estimated, chords=chords)


def summarize_file(path: str | Path) -> ScoreSummary:
    return summarize(load_score(path))


def merge_pages(scores: list[stream.Score]) -> stream.Score:
    """Junta páginas reconhecidas separadamente numa única partitura.

    Cada página vira uma sequência de compassos que é anexada à parte de mesmo
    índice. Os compassos são renumerados em sequência.
    """
    if not scores:
        raise ValueError("Nenhuma página para juntar")
    if len(scores) == 1:
        return scores[0]

    merged = stream.Score()
    part_count = max(len(s.parts) for s in scores)
    for index in range(part_count):
        first_source = next(s.parts[index] for s in scores if index < len(s.parts))
        # Mantém PartStaff e o id original para não separar as pautas do piano.
        part = stream.PartStaff() if isinstance(first_source, stream.PartStaff) else stream.Part()
        part.id = first_source.id
        number = 1
        for page in scores:
            if index >= len(page.parts):
                continue
            source = page.parts[index]
            if number == 1:
                part.partName = source.partName
                instrument = source.getInstrument(returnDefault=False)
                if instrument is not None:
                    part.insert(0, instrument)
            for m in source.getElementsByClass(stream.Measure):
                m.number = number
                number += 1
                part.append(m)
        merged.insert(0, part)
    return merged


def _logical_parts(score: stream.Score) -> list[list[stream.Part]]:
    """Agrupa as pautas de um mesmo instrumento (ex.: as duas mãos do piano).

    O music21 importa cada pauta de uma parte MusicXML com várias pautas como
    um ``PartStaff`` separado, com id ``<id da parte>-Staff<n>``.
    """
    groups: dict[str, list[stream.Part]] = {}
    for part in score.parts:
        part_id = str(part.id)
        base = part_id.rsplit("-Staff", 1)[0] if isinstance(part, stream.PartStaff) else part_id
        groups.setdefault(base, []).append(part)
    return list(groups.values())


def _summarize_part(staves: list[stream.Part], index: int) -> PartSummary:
    first = staves[0]
    instrument = first.getInstrument(returnDefault=False)
    measure_numbers: set[int] = set()
    events: list[Event] = []
    for staff_number, staff in enumerate(staves, start=1):
        measure_numbers.update(m.number for m in staff.recurse().getElementsByClass(stream.Measure))
        events.extend(_events(staff, staff_number))
    events.sort(key=lambda e: (e.measure, e.offset, e.staff, e.pitches))

    name = first.partName or (instrument.partName if instrument is not None else None)
    return PartSummary(
        name=name or f"Parte {index}",
        instrument=instrument.instrumentName if instrument is not None else None,
        staves=len(staves),
        measures=len(measure_numbers),
        events=events,
    )


def _events(staff: stream.Part, staff_number: int) -> list[Event]:
    events: list[Event] = []
    for element in staff.recurse().notesAndRests:
        if element.duration.isGrace or isinstance(element, harmony.Harmony):  # cifra não é nota
            continue
        measure = element.getContextByClass(stream.Measure)
        if isinstance(element, chord.Chord):
            pitches = tuple(sorted(p.nameWithOctave for p in element.pitches))
        elif isinstance(element, note.Note):
            pitches = (element.pitch.nameWithOctave,)
        else:
            pitches = ()
        voice = element.getContextByClass(stream.Voice)
        events.append(
            Event(
                measure=measure.number if measure is not None else 0,
                offset=float(element.offset),
                duration=float(element.quarterLength),
                pitches=pitches,
                tie=element.tie.type if element.tie is not None else None,
                voice=int(voice.id) if voice is not None and str(voice.id).isdigit() else None,
                staff=staff_number,
            )
        )
    return events


def _chord_mark(symbol: harmony.ChordSymbol) -> ChordSymbolMark:
    measure = symbol.getContextByClass(stream.Measure)
    offset = float(symbol.getOffsetInHierarchy(measure)) if measure is not None else 0.0
    return ChordSymbolMark(_measure_of(symbol), offset, from_figure(symbol.figure))


def _measure_of(element) -> int:
    measure = element.getContextByClass(stream.Measure)
    return measure.number if measure is not None else 0


def _dedupe(items):
    """Remove repetições consecutivas (a mesma armadura repetida a cada sistema)."""
    result = []
    for item in items:
        signature = {k: v for k, v in vars(item).items() if k != "measure"}
        if result and {k: v for k, v in vars(result[-1]).items() if k != "measure"} == signature:
            continue
        result.append(item)
    return result
