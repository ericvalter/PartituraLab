"""Cifras (símbolos de acorde) lidas da imagem e gravadas no MusicXML como ``<harmony>``.

Três passos, todos sem depender do motor de OMR:

1. ``chord_marks``: textos do OCR acima da pauta -> cifras, juntando as empilhadas
   (``Ab`` sobre ``C`` = ``Ab/C``; ``11+`` sobre ``Gb9`` = ``Gb9(#11)``).
2. ``place_marks``: posição x da cifra -> compasso e tempo, pelas barras de compasso
   e colunas de notas de ``page_layout.System``.
3. ``add_chord_symbols``: grava na parte de cima (music21 ``ChordSymbol``).

A letra da música é ignorada de propósito (pedido do Eric).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from fractions import Fraction

from music21 import harmony, key, stream

from .page_layout import System

# Ordem dos bemóis na armadura: Si, Mi, Lá, Ré, Sol, Dó, Fá.
_FLAT_ORDER = "BEADGCF"
# O OCR costuma ler o ♭ como "6", "9" ou "0" (e o Ré como "0"). Só trocamos quando a
# nota é bemol na armadura: um Ré natural com sexta (D6) numa peça em Ré♭ é raro.
_FLAT_LOOKALIKES = "690"
_ALWAYS_FLAT = "lh♭"  # nunca são sufixo de acorde
_QUALITY = r"maj|M|m(?!aj)|dim|°|aug|\+|sus|"
_SUFFIX = re.compile(
    rf"^(?P<quality>{_QUALITY})(?P<ext>\d{{1,2}})?(?P<alts>(?:\(?(?:[b#]\d{{1,2}}|\d{{1,2}}[+-]|add\d{{1,2}})\)?)*)$"
)
_ALT = re.compile(r"[b#]\d{1,2}|\d{1,2}[+-]|add\d{1,2}")
_UPPER_ONLY = re.compile(r"^(?:\d{1,2}[+-]?|[b#]\d{1,2})$")  # "7", "11+", "b9": parte de cima


@dataclass
class Chord:
    root: str  # "Db"
    quality: str = ""  # "", "m", "dim", "sus"...
    ext: str = ""  # "7", "9"...
    alts: list[str] = field(default_factory=list)  # ["#11"], ["b5"]
    bass: str | None = None  # "C" em "Ab/C"

    @property
    def text(self) -> str:
        alts = f"({','.join(self.alts)})" if self.alts else ""
        bass = f"/{self.bass}" if self.bass else ""
        return f"{self.root}{self.quality}{self.ext}{alts}{bass}"

    @property
    def is_bare_note(self) -> bool:
        return not (self.quality or self.ext or self.alts or self.bass)


def flat_letters(fifths: int) -> str:
    """Notas que a armadura bemoliza (``-5`` -> ``"BEADG"``)."""
    return _FLAT_ORDER[: -fifths] if fifths < 0 else ""


def parse_chord(text: str, flats: str = "") -> Chord | None:
    """Cifra lida pelo OCR -> ``Chord``, tolerando os erros comuns com o ♭; ``None`` se não for cifra."""
    text = text.strip().replace(" ", "").replace("♯", "#")
    if "/" in text:
        upper, _, lower = text.partition("/")
        chord, bass = parse_chord(upper, flats), parse_chord(lower, flats)
        if chord is None or bass is None or not bass.is_bare_note or chord.bass:
            return None
        chord.bass = bass.root
        return chord
    if len(text) >= 2 and text[0] == "0":
        text = "D" + text[1:]  # Ré lido como zero
    if not text or text[0] not in "ABCDEFG":
        return None
    root, rest = text[0], text[1:]
    if rest[:1] in ("b", "#"):
        root, rest = root + rest[0], rest[1:]
    elif rest[:1] and rest[0] in _ALWAYS_FLAT:
        root, rest = root + "b", rest[1:]
    elif rest[:1] and rest[0] in _FLAT_LOOKALIKES and root in flats:
        root, rest = root + "b", rest[1:]
    match = _SUFFIX.match(rest)
    if match and not match.group("ext") and rest.endswith("+") and _SUFFIX.match(rest[:-1]):
        match = _SUFFIX.match(rest[:-1])  # "Gb9+": o "+" é do "11+" escrito logo acima
    if not match:
        return None
    quality = match.group("quality").replace("°", "dim").replace("+", "aug").replace("M", "maj")
    alts = [_normalize_alt(a) for a in _ALT.findall(match.group("alts"))]
    return Chord(root, quality, match.group("ext") or "", alts)


def _normalize_alt(alt: str) -> str:
    if alt.endswith("+"):
        return "#" + alt[:-1]
    if alt.endswith("-"):
        return "b" + alt[:-1]
    return alt


@dataclass
class TextBox:
    """Um texto achado pelo OCR, em pixels da imagem; ``alt`` é uma segunda leitura do mesmo recorte."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    alt: str | None = None

    @property
    def x(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class ChordMark:
    """Cifra achada na página, ainda sem tempo: sistema e posição x."""

    system: int
    x: float
    text: str


def chord_marks(boxes: list[TextBox], system: int, flats: str = "") -> list[ChordMark]:
    """Textos da faixa acima de um sistema -> cifras, juntando as que estão empilhadas."""
    parsed: list[tuple[TextBox, Chord | str]] = []
    for box in boxes:
        reading = _read_box(box, flats)
        if reading is not None:
            parsed.append((box, reading))
    parsed.sort(key=lambda item: item[0].y0)

    used: set[int] = set()
    marks: list[ChordMark] = []
    for i, (box, reading) in enumerate(parsed):
        if i in used:
            continue
        below = next(
            (j for j in range(i + 1, len(parsed)) if j not in used and _stacked(box, parsed[j][0])),
            None,
        )
        if below is not None:
            merged = _merge_stack(reading, parsed[below][1])
            if merged is not None:
                used.update((i, below))
                marks.append(ChordMark(system, parsed[below][0].x, merged.text))
                continue
        if isinstance(reading, Chord):
            used.add(i)
            marks.append(ChordMark(system, box.x, reading.text))
    return sorted(marks, key=lambda m: m.x)


def _read_box(box: TextBox, flats: str) -> Chord | str | None:
    """Cifra, ou o texto de cima de uma cifra empilhada ("11+", "7"), ou ``None``."""
    texts = [t.strip() for t in (box.text, box.alt) if t and t.strip()]
    for text in texts:
        chord = parse_chord(text, flats)
        if chord is not None:
            return chord
    return next((t for t in texts if _UPPER_ONLY.match(t)), None)


def _stacked(upper: TextBox, lower: TextBox) -> bool:
    overlap = min(upper.x1, lower.x1) - max(upper.x0, lower.x0)
    narrow = min(upper.x1 - upper.x0, lower.x1 - lower.x0)
    height = upper.y1 - upper.y0
    return overlap > 0.3 * narrow and 0 <= lower.y0 - upper.y0 <= 1.6 * height


def _merge_stack(upper: Chord | str, lower: Chord | str) -> Chord | None:
    if isinstance(upper, Chord) and isinstance(lower, Chord) and lower.is_bare_note and not upper.bass:
        upper.bass = lower.root  # baixo invertido escrito embaixo: Ab sobre C = Ab/C
        return upper
    if isinstance(upper, str) and isinstance(lower, Chord):
        alt = _normalize_alt(upper)
        if alt.isdigit() and not lower.ext:
            lower.ext = alt  # "7" sobre "A5-" = A7(b5)
        else:
            lower.alts.append(alt)  # "11+" sobre "Gb9" = Gb9(#11)
        return lower
    return None


@dataclass(frozen=True)
class PlacedChord:
    measure: int
    offset: float  # em semínimas desde o início do compasso
    text: str


@dataclass
class MeasureInfo:
    number: int
    length: float  # duração do compasso em semínimas
    onsets: list[float]  # onde começa alguma nota (todas as partes)


def place_marks(
    marks: list[ChordMark], systems: list[System], measures: list[list[MeasureInfo]]
) -> list[PlacedChord]:
    """Cifra -> compasso e tempo. ``measures[i]`` são os compassos do sistema ``i``."""
    placed: dict[tuple[int, float], PlacedChord] = {}
    for mark in marks:
        if mark.system >= len(systems) or mark.system >= len(measures) or not measures[mark.system]:
            continue
        system, row = systems[mark.system], measures[mark.system]
        bounds = _measure_bounds(system, len(row))
        # O que passa da última barra ainda é do último compasso.
        index = next((k for k, (_, right) in enumerate(bounds) if mark.x < right), len(row) - 1)
        left, right = bounds[index]
        info = row[index]
        offset = _offset_in_measure(mark.x, left, right, info, system.columns)
        placed[(info.number, offset)] = PlacedChord(info.number, offset, mark.text)
    return sorted(placed.values(), key=lambda c: (c.measure, c.offset))


def _measure_bounds(system: System, count: int) -> list[tuple[float, float]]:
    """(esquerda, direita) de cada compasso; sem barras suficientes, divide o sistema por igual."""
    bars = system.barlines
    if len(bars) < count:
        end = bars[-1] if bars else max(system.columns, default=system.start) + 2 * system.unit
        step = (end - system.start) / count
        bars = [system.start + step * (k + 1) for k in range(count)]
    edges = [system.start, *bars[:count]]
    return list(zip(edges, edges[1:]))


def _offset_in_measure(
    x: float, left: float, right: float, info: MeasureInfo, columns: list[float]
) -> float:
    if not info.onsets:
        return 0.0
    inside = [c for c in columns if left < c < right]
    if len(inside) == len(info.onsets):  # uma coluna de notas por tempo: casa direto
        nearest = min(range(len(inside)), key=lambda k: abs(inside[k] - x))
        return info.onsets[nearest]
    # Senão, estima a posição de cada tempo entre a 1ª nota e a barra seguinte.
    start = inside[0] if inside else left
    end = max(right, start + 1)
    first = info.onsets[0]
    span = max(info.length - first, 1e-9)

    def expected(onset: float) -> float:
        return start + (end - start) * (onset - first) / span

    return min(info.onsets, key=lambda onset: abs(expected(onset) - x))


def measure_infos(score: stream.Score) -> dict[int, MeasureInfo]:
    """Duração e começos de nota de cada compasso, juntando todas as partes."""
    infos: dict[int, MeasureInfo] = {}
    for part in score.parts:
        for m in part.getElementsByClass(stream.Measure):
            info = infos.setdefault(m.number, MeasureInfo(m.number, float(m.barDuration.quarterLength), []))
            for n in m.recurse().notes:
                if isinstance(n, harmony.Harmony) or n.duration.isGrace:
                    continue
                onset = float(Fraction(n.getOffsetInHierarchy(m)).limit_denominator(64))
                if onset not in info.onsets:
                    info.onsets.append(onset)
    for info in infos.values():
        info.onsets.sort()
    return infos


def key_fifths(score: stream.Score) -> int:
    found = score.parts[0].recurse().getElementsByClass(key.KeySignature).first() if score.parts else None
    return found.sharps if found is not None else 0


def to_figure(text: str) -> str:
    """Nossa grafia (``Ab/C``, ``Gb9(#11)``) -> a do music21 (``A-/C``, ``G-9#11``)."""
    figure = re.sub(r"(^|/)([A-G])b", r"\1\2-", text)
    return figure.replace("(", "").replace(")", "").replace(",", "")


def from_figure(figure: str) -> str:
    """Grafia do music21 -> a nossa, com ``b`` para bemol (``A-/C`` -> ``Ab/C``)."""
    text = re.sub(r"(^|/)([A-G])-", r"\1\2b", figure)
    # Ao reler o MusicXML, o music21 escreve "Gb9 add #11"; voltamos para "Gb9(#11)".
    text = re.sub(r"\s+(?:add|alter)\s+([#b-]?\d+)", lambda m: f"({m.group(1).replace('-', 'b')})", text)
    text = re.sub(r"(?<=\d)([#b]\d{1,2})", r"(\1)", text)  # "A7b5" -> "A7(b5)"
    return text.replace(")(", ",")


def add_chord_symbols(score: stream.Score, chords: list[PlacedChord]) -> int:
    """Grava as cifras na parte de cima; devolve quantas foram gravadas."""
    if not score.parts:
        return 0
    top = score.parts[0]
    written = 0
    for placed in chords:
        measure = top.measure(placed.measure)
        if measure is None:
            continue
        try:
            symbol = harmony.ChordSymbol(to_figure(placed.text))
        except Exception:  # cifra que o music21 não entende: melhor não gravar do que gravar errado
            continue
        measure.insert(placed.offset, symbol)
        written += 1
    return written
