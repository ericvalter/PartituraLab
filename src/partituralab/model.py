"""Modelo de dados do resumo musical extraído de uma partitura.

O formato canônico de armazenamento é o MusicXML (padrão aberto, lido por
MuseScore, Finale, Sibelius etc.). Este módulo define um *resumo* derivado
dele, em JSON, com os parâmetros que o projeto precisa conferir e, mais
tarde, tocar: instrumentos, armaduras, fórmulas de compasso, andamentos e
cada evento (nota, acorde ou pausa) com sua duração.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Event:
    """Uma nota, acorde ou pausa dentro de uma parte."""

    measure: int
    offset: float  # posição em semínimas desde o início do compasso
    duration: float  # duração em semínimas (1.0 = semínima)
    pitches: tuple[str, ...]  # vazio para pausa; ex.: ("C4", "E4", "G4")
    tie: str | None = None  # "start", "continue", "stop" ou None
    voice: int | None = None
    staff: int = 1  # pauta dentro do instrumento (1 = superior)

    @property
    def is_rest(self) -> bool:
        return not self.pitches


@dataclass(frozen=True)
class KeyChange:
    measure: int
    fifths: int  # -7..7 (negativo = bemóis, positivo = sustenidos)
    mode: str | None = None  # "major", "minor" ou None se não indicado


@dataclass(frozen=True)
class TimeChange:
    measure: int
    signature: str  # ex.: "4/4", "6/8"


@dataclass(frozen=True)
class TempoChange:
    measure: int
    bpm: float | None
    text: str | None = None


@dataclass(frozen=True)
class ChordSymbolMark:
    """Cifra escrita sobre a pauta (ex.: "Ab/C"), no compasso e tempo em que o acorde muda."""

    measure: int
    offset: float  # em semínimas desde o início do compasso
    text: str


@dataclass
class PartSummary:
    name: str
    instrument: str | None
    staves: int
    measures: int
    events: list[Event] = field(default_factory=list)


@dataclass
class ScoreSummary:
    parts: list[PartSummary]
    key_changes: list[KeyChange]
    time_changes: list[TimeChange]
    tempo_changes: list[TempoChange]
    estimated_key: str | None = None  # tonalidade estimada pela análise harmônica
    warnings: list[str] = field(default_factory=list)  # pontos para conferir à mão
    chords: list[ChordSymbolMark] = field(default_factory=list)  # cifras, da parte de cima

    @property
    def instrument_count(self) -> int:
        return len(self.parts)

    @property
    def has_modulation(self) -> bool:
        """Verdadeiro se a armadura muda ao longo da música."""
        return len({(k.fifths, k.mode) for k in self.key_changes}) > 1

    def to_dict(self) -> dict:
        data = asdict(self)
        data["instrument_count"] = self.instrument_count
        data["has_modulation"] = self.has_modulation
        return data

    def save_json(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
