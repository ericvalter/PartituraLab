"""Compara o resumo reconhecido com uma referência (gabarito) e mede a fidelidade."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .model import Event, ScoreSummary


@dataclass
class Fidelity:
    instruments_ok: bool  # mesmo número de instrumentos
    keys_ok: bool  # mesma sequência de armaduras
    times_ok: bool  # mesma sequência de fórmulas de compasso
    tempos_ok: bool  # mesmos andamentos (bpm)
    pitch_accuracy: float  # 0..1, alturas na ordem certa (ignora duração)
    rhythm_accuracy: float  # 0..1, durações na ordem certa (ignora altura)
    event_accuracy: float  # 0..1, altura E duração corretas
    expected_events: int
    recognized_events: int

    @property
    def score(self) -> float:
        """Nota geral de 0 a 100 (eventos pesam mais que os metadados)."""
        meta = (self.instruments_ok + self.keys_ok + self.times_ok + self.tempos_ok) / 4
        return round(100 * (0.7 * self.event_accuracy + 0.3 * meta), 1)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["score"] = self.score
        return data


def compare(expected: ScoreSummary, recognized: ScoreSummary) -> Fidelity:
    exp_events = _flatten(expected)
    rec_events = _flatten(recognized)
    return Fidelity(
        instruments_ok=expected.instrument_count == recognized.instrument_count,
        keys_ok=[(k.fifths) for k in expected.key_changes] == [(k.fifths) for k in recognized.key_changes],
        times_ok=[t.signature for t in expected.time_changes]
        == [t.signature for t in recognized.time_changes],
        tempos_ok=[t.bpm for t in expected.tempo_changes] == [t.bpm for t in recognized.tempo_changes],
        pitch_accuracy=_sequence_accuracy([e.pitches for e in exp_events], [e.pitches for e in rec_events]),
        rhythm_accuracy=_sequence_accuracy(
            [e.duration for e in exp_events], [e.duration for e in rec_events]
        ),
        event_accuracy=_sequence_accuracy(
            [(e.pitches, e.duration) for e in exp_events],
            [(e.pitches, e.duration) for e in rec_events],
        ),
        expected_events=len(exp_events),
        recognized_events=len(rec_events),
    )


def _flatten(summary: ScoreSummary) -> list[Event]:
    """Todos os eventos, pauta por pauta (de cima para baixo), em ordem.

    Comparar por pauta separa dois tipos de erro: um motor que lê as notas
    certas mas agrupa as pautas no instrumento errado perde só no critério
    ``instruments_ok``, não na precisão das notas.

    Pausas consecutivas no mesmo compasso são somadas, para não punir um motor
    que escreve duas pausas de semínima onde o gabarito tem uma de mínima.
    """
    events: list[Event] = []
    for part in summary.parts:
        for staff in sorted({e.staff for e in part.events}):
            merged: list[Event] = []
            for event in (e for e in part.events if e.staff == staff):
                if merged and event.is_rest and merged[-1].is_rest and merged[-1].measure == event.measure:
                    last = merged.pop()
                    event = Event(last.measure, last.offset, last.duration + event.duration, (), staff=staff)
                merged.append(event)
            events.extend(merged)
    return events


def _sequence_accuracy(expected: list, recognized: list) -> float:
    """1 - distância de edição normalizada pelo maior tamanho (0 = nada certo)."""
    if not expected and not recognized:
        return 1.0
    distance = _edit_distance(expected, recognized)
    return round(max(0.0, 1 - distance / max(len(expected), len(recognized))), 4)


def _edit_distance(a: list, b: list) -> int:
    previous = list(range(len(b) + 1))
    for i, item_a in enumerate(a, start=1):
        current = [i] + [0] * len(b)
        for j, item_b in enumerate(b, start=1):
            current[j] = min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (item_a != item_b),
            )
        previous = current
    return previous[-1]
