"""Correção manual da leitura: edita notas e pausas direto no MusicXML.

Cada ``<note>`` recebe um ``id`` estável (``n1``, ``n2``...). O Verovio mantém
esses ids no desenho, e o app usa a posição desenhada para saber em qual nota
o usuário clicou. As edições mexem só no elemento afetado (e no ``<backup>``
seguinte, para não desalinhar as outras vozes), então o resto do arquivo lido
pelo motor fica intacto. Cada edição guarda o estado anterior para desfazer.
"""

from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from .analysis import load_score, summarize
from .model import ScoreSummary

DOCTYPE = (
    '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" '
    '"http://www.musicxml.org/dtds/partwise.dtd">'
)

STEPS = ["C", "D", "E", "F", "G", "A", "B"]
STEP_NAMES = {"C": "Dó", "D": "Ré", "E": "Mi", "F": "Fá", "G": "Sol", "A": "Lá", "B": "Si"}
ALTER_SIGNS = {-2: "𝄫", -1: "♭", 0: "", 1: "♯", 2: "𝄪"}
ACCIDENTAL_XML = {-2: "flat-flat", -1: "flat", 0: "natural", 1: "sharp", 2: "double-sharp"}
#: Tipo MusicXML -> (duração em semínimas, nome em português)
NOTE_TYPES = {
    "whole": (Fraction(4), "semibreve"),
    "half": (Fraction(2), "mínima"),
    "quarter": (Fraction(1), "semínima"),
    "eighth": (Fraction(1, 2), "colcheia"),
    "16th": (Fraction(1, 4), "semicolcheia"),
    "32nd": (Fraction(1, 8), "fusa"),
    "64th": (Fraction(1, 16), "semifusa"),
}
#: Ordem em que o sharp/flat aparece na armadura (para saber a alteração de cada nota).
SHARP_ORDER = ["F", "C", "G", "D", "A", "E", "B"]
UNDO_LIMIT = 200


class EditError(ValueError):
    """Edição impossível (ex.: apagar a única nota de uma parte)."""


@dataclass(frozen=True)
class NoteInfo:
    """O que o app mostra sobre a nota selecionada."""

    id: str
    part_name: str
    measure: str
    staff: int
    is_rest: bool
    step: str | None
    alter: int
    octave: int | None
    type: str | None
    dots: int
    in_chord: bool

    def describe(self) -> str:
        what = "Pausa" if self.is_rest else pitch_name(self.step, self.alter, self.octave)
        if self.type in NOTE_TYPES:
            what += f" ({NOTE_TYPES[self.type][1]}{' pontuada' * min(self.dots, 1)}{' dupla' * (self.dots > 1)})"
        return f"Compasso {self.measure} · {self.part_name} · {what}"


def pitch_name(step: str | None, alter: int, octave: int | None) -> str:
    """Ex.: ('B', -2, 2) -> 'Si𝄫2'."""
    return f"{STEP_NAMES.get(step or '', '?')}{ALTER_SIGNS.get(alter, '')}{octave if octave is not None else ''}"


def key_alter(fifths: int, step: str) -> int:
    """Alteração que a armadura dá à nota ``step`` (ex.: Ré♭ maior, B -> -1)."""
    if fifths > 0:
        return 1 if step in SHARP_ORDER[:fifths] else 0
    if fifths < 0:
        return -1 if step in SHARP_ORDER[::-1][: -fifths] else 0
    return 0


def ensure_note_ids(musicxml: str | Path) -> None:
    """Grava ids nas notas que ainda não têm (o app precisa deles para o clique)."""
    path = Path(musicxml)
    tree = ET.parse(path)
    if _assign_ids(tree.getroot()):
        path.write_bytes(_serialize(tree.getroot()))


def _assign_ids(root: ET.Element) -> bool:
    used = {n.get("id") for n in root.iter("note") if n.get("id")}
    counter = 0
    changed = False
    for note in root.iter("note"):
        if note.get("id"):
            continue
        counter += 1
        while f"n{counter}" in used:
            counter += 1
        note.set("id", f"n{counter}")
        used.add(f"n{counter}")
        changed = True
    return changed


def _serialize(root: ET.Element) -> bytes:
    body = ET.tostring(root, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{DOCTYPE}\n{body}\n'.encode("utf-8")


class ScoreEditor:
    """Edita o MusicXML de uma leitura e mantém o resumo JSON em dia."""

    def __init__(self, musicxml: str | Path, summary_json: str | Path | None = None, warnings=None):
        self.musicxml = Path(musicxml)
        self.summary_json = Path(summary_json) if summary_json else None
        self.warnings = list(warnings or [])
        self.root = ET.parse(self.musicxml).getroot()
        if _assign_ids(self.root):
            self.musicxml.write_bytes(_serialize(self.root))
        self._undo: list[bytes] = []
        self._redo: list[bytes] = []
        self._index()

    # ---- consulta -------------------------------------------------------------

    def _index(self) -> None:
        self._notes: dict[str, tuple[ET.Element, ET.Element, ET.Element]] = {}
        names = {
            sp.get("id"): (sp.findtext("part-name") or "").strip()
            for sp in self.root.iter("score-part")
        }
        self._part_names = {}
        for number, part in enumerate(self.root.findall("part"), start=1):
            self._part_names[part] = names.get(part.get("id")) or f"Parte {number}"
            for measure in part.findall("measure"):
                for note in measure.findall("note"):
                    self._notes[note.get("id")] = (note, measure, part)

    def note_ids(self) -> list[str]:
        return list(self._notes)

    def info(self, note_id: str) -> NoteInfo:
        note, measure, part = self._get(note_id)
        pitch = note.find("pitch")
        return NoteInfo(
            id=note_id,
            part_name=self._part_names[part],
            measure=measure.get("number", "?"),
            staff=int(note.findtext("staff") or 1),
            is_rest=note.find("rest") is not None,
            step=pitch.findtext("step") if pitch is not None else None,
            alter=int(float(pitch.findtext("alter") or 0)) if pitch is not None else 0,
            octave=int(pitch.findtext("octave")) if pitch is not None else None,
            type=note.findtext("type"),
            dots=len(note.findall("dot")),
            in_chord=self._chord_of(note, measure) != [note],
        )

    def neighbor(self, note_id: str, step: int) -> str | None:
        """Nota anterior (-1) ou seguinte (+1) na mesma parte e pauta."""
        note, _measure, part = self._get(note_id)
        staff = note.findtext("staff") or "1"
        same = [
            n.get("id")
            for m in part.findall("measure")
            for n in m.findall("note")
            if (n.findtext("staff") or "1") == staff and n.find("grace") is None
        ]
        index = same.index(note_id) + step
        return same[index] if 0 <= index < len(same) else None

    def key_alter_at(self, note_id: str, step: str) -> int:
        """Alteração que a armadura vigente no compasso da nota dá a ``step``."""
        _note, measure, part = self._get(note_id)
        return key_alter(self._fifths_at(part, measure), step)

    def measure_fill(self, note_id: str) -> tuple[Fraction, Fraction | None]:
        """(tempos ocupados pela voz da nota, tempos que o compasso pede), em semínimas."""
        note, measure, part = self._get(note_id)
        divisions = self._divisions_at(part, measure)
        voice, staff = note.findtext("voice"), note.findtext("staff")
        filled = sum(
            Fraction(int(n.findtext("duration") or 0), divisions)
            for n in measure.findall("note")
            if n.findtext("voice") == voice
            and n.findtext("staff") == staff
            and n.find("chord") is None
            and n.find("grace") is None
        )
        return filled, self._expected_length(part, measure)

    # ---- edições --------------------------------------------------------------

    def set_pitch(self, note_id: str, step: str, alter: int, octave: int) -> None:
        """Troca a altura (uma pausa vira nota)."""
        self.change(note_id, pitch=(step, alter, octave))

    def set_duration(self, note_id: str, note_type: str, dots: int = 0) -> None:
        """Troca a figura (vale para o acorde inteiro, se a nota estiver num acorde)."""
        self.change(note_id, duration=(note_type, dots))

    def change(
        self,
        note_id: str,
        pitch: tuple[str, int, int] | None = None,
        duration: tuple[str, int] | None = None,
    ) -> None:
        """Altura ``(step, alter, octave)`` e/ou figura ``(tipo, pontos)`` numa só edição."""
        if pitch is not None and (pitch[0] not in STEPS or pitch[1] not in ALTER_SIGNS):
            raise EditError(f"Altura inválida: {pitch}")
        if duration is not None and (duration[0] not in NOTE_TYPES or not 0 <= duration[1] <= 2):
            raise EditError(f"Duração inválida: {duration}")
        note, measure, part = self._get(note_id)
        self._checkpoint()
        if pitch is not None:
            _set_pitch(note, *pitch)
            self._refresh_accidentals(part, measure)
        if duration is not None:
            note_type, dots = duration
            quarters = NOTE_TYPES[note_type][0] * (2 - Fraction(1, 2**dots))
            divisions = self._divisions_for(part, measure, quarters)
            new = int(quarters * divisions)
            chord = self._chord_of(note, measure)
            old = int(chord[0].findtext("duration") or 0)
            for member in chord:
                _set_duration(member, new, note_type, dots)
            self._shift_backup(chord[-1], measure, new - old)
            _drop_beams(measure, note)
        self._commit()

    def rename_parts(self, names: list[str]) -> None:
        """Troca os nomes das partes, de cima para baixo (nomes vazios ficam como estão)."""
        self._checkpoint()
        for score_part, name in zip(self.root.iter("score-part"), names):
            if not name.strip():
                continue
            element = score_part.find("part-name")
            if element is None:
                element = ET.Element("part-name")
                score_part.insert(0, element)
            element.text = name.strip()
        self._commit()

    def to_rest(self, note_id: str) -> None:
        """Troca a nota por uma pausa de mesma duração."""
        note, measure, part = self._get(note_id)
        chord = self._chord_of(note, measure)
        self._checkpoint()
        if len(chord) > 1:  # num acorde, só tira a nota do acorde
            self._remove_from_chord(note, measure, chord)
        else:
            _make_rest(note)
        self._refresh_accidentals(part, measure)
        self._commit()

    def delete(self, note_id: str) -> None:
        """Apaga a nota ou pausa (o compasso encurta; as outras vozes seguem alinhadas)."""
        note, measure, part = self._get(note_id)
        chord = self._chord_of(note, measure)
        if len(self._notes) == 1:
            raise EditError("Não dá para apagar a última nota da partitura.")
        self._checkpoint()
        if len(chord) > 1:
            self._remove_from_chord(note, measure, chord)
        else:
            self._shift_backup(note, measure, -int(note.findtext("duration") or 0))
            measure.remove(note)
            _drop_beams(measure, note)
        self._refresh_accidentals(part, measure)
        self._commit()

    def insert_after(self, note_id: str, rest: bool = False) -> str:
        """Insere uma cópia da nota (ou uma pausa de mesma duração) logo depois dela.

        Devolve o id do elemento novo, para o app selecioná-lo e o usuário ajustar.
        """
        note, measure, part = self._get(note_id)
        chord = self._chord_of(note, measure)
        self._checkpoint()
        new = copy.deepcopy(chord[0])
        for tag in ("chord", "beam", "notations", "lyric", "tie", "accidental"):
            for child in new.findall(tag):
                new.remove(child)
        new.set("id", self._new_id())
        if not rest and note is not chord[0]:  # copia a altura da nota clicada do acorde
            pitch = new.find("pitch")
            new.remove(pitch)
            _insert_child(new, copy.deepcopy(note.find("pitch")), after=("grace", "cue"))
        if rest:
            _make_rest(new)
        measure.insert(list(measure).index(chord[-1]) + 1, new)
        self._shift_backup(new, measure, int(new.findtext("duration") or 0))
        _drop_beams(measure, note)
        self._refresh_accidentals(part, measure)
        self._commit()
        return new.get("id")

    # ---- desfazer -------------------------------------------------------------

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def rollback(self) -> None:
        """Descarta a última edição sem deixar rastro no refazer (usado quando o desenho falha)."""
        if self._undo:
            self._restore(self._undo.pop())

    def undo(self) -> None:
        if self._undo:
            self._redo.append(_serialize(self.root))
            self._restore(self._undo.pop())

    def redo(self) -> None:
        if self._redo:
            self._undo.append(_serialize(self.root))
            self._restore(self._redo.pop())

    # ---- gravação -------------------------------------------------------------

    def summary(self) -> ScoreSummary:
        """Refaz o resumo a partir do MusicXML gravado e salva o JSON, se houver."""
        summary = summarize(load_score(self.musicxml))
        summary.warnings = self.warnings
        if self.summary_json is not None:
            summary.save_json(self.summary_json)
        return summary

    # ---- internos -------------------------------------------------------------

    def _get(self, note_id: str):
        try:
            return self._notes[note_id]
        except KeyError:
            raise EditError(f"Nota {note_id} não existe mais.") from None

    def _checkpoint(self) -> None:
        self._undo.append(_serialize(self.root))
        del self._undo[:-UNDO_LIMIT]
        self._redo.clear()

    def _commit(self) -> None:
        self._index()
        self._write()

    def _write(self) -> None:
        self.musicxml.write_bytes(_serialize(self.root))

    def _restore(self, data: bytes) -> None:
        self.root = ET.fromstring(data)
        self._commit()

    def _new_id(self) -> str:
        number = len(self._notes) + 1
        while f"n{number}" in self._notes:
            number += 1
        return f"n{number}"

    @staticmethod
    def _chord_of(note: ET.Element, measure: ET.Element) -> list[ET.Element]:
        """A nota e as demais do mesmo acorde (a 1ª não tem ``<chord/>``)."""
        children = [c for c in measure if c.tag == "note"]
        index = children.index(note)
        start = index
        while start > 0 and children[start].find("chord") is not None:
            start -= 1
        end = index + 1
        while end < len(children) and children[end].find("chord") is not None:
            end += 1
        return children[start:end]

    def _remove_from_chord(self, note, measure, chord) -> None:
        if note is chord[0]:  # a próxima assume o papel de 1ª nota do acorde
            chord[1].remove(chord[1].find("chord"))
            for tag in ("beam", "lyric"):
                for child in note.findall(tag):
                    _insert_child(chord[1], child, after=("stem", "notehead", "staff"))
        measure.remove(note)

    @staticmethod
    def _shift_backup(note: ET.Element, measure: ET.Element, delta: int) -> None:
        """Ajusta o ``<backup>`` depois da voz para as outras vozes não andarem."""
        if not delta:
            return
        children = list(measure)
        for element in children[children.index(note) + 1 :]:
            if element.tag == "backup":
                duration = element.find("duration")
                value = int(duration.text) + delta
                if value > 0:
                    duration.text = str(value)
                else:
                    measure.remove(element)
                return
            if element.tag == "forward":
                return

    def _attribute_at(self, part: ET.Element, measure: ET.Element, path: str) -> str | None:
        value = None
        for m in part.findall("measure"):
            for attributes in m.findall("attributes"):
                found = attributes.findtext(path)
                if found is not None:
                    value = found
            if m is measure:
                break
        return value

    def _divisions_at(self, part, measure) -> int:
        return int(self._attribute_at(part, measure, "divisions") or 1)

    def _fifths_at(self, part, measure) -> int:
        return int(self._attribute_at(part, measure, "key/fifths") or 0)

    def _expected_length(self, part, measure) -> Fraction | None:
        beats = self._attribute_at(part, measure, "time/beats")
        beat_type = self._attribute_at(part, measure, "time/beat-type")
        if not beats or not beat_type or not beats.isdigit():
            return None
        return Fraction(int(beats) * 4, int(beat_type))

    def _divisions_for(self, part, measure, quarters: Fraction) -> int:
        """Divisões vigentes, multiplicando-as na parte toda se a nova figura não couber."""
        divisions = self._divisions_at(part, measure)
        if (quarters * divisions).denominator == 1:
            return divisions
        factor = (quarters * divisions).denominator
        for element in part.iter():
            if element.tag in ("divisions", "duration") and element.text:
                element.text = str(int(element.text) * factor)
        return divisions * factor

    def _refresh_accidentals(self, part, measure) -> None:
        """Mostra ♭/♯/♮ só onde a armadura e as notas anteriores do compasso não bastam."""
        fifths = self._fifths_at(part, measure)
        current: dict[tuple[str, str, str], int] = {}
        for note in measure.findall("note"):
            pitch = note.find("pitch")
            if pitch is None:
                continue
            step, octave = pitch.findtext("step"), pitch.findtext("octave")
            alter = int(float(pitch.findtext("alter") or 0))
            slot = (note.findtext("staff") or "1", step, octave)
            expected = current.get(slot, key_alter(fifths, step))
            accidental = note.find("accidental")
            tied_from_before = any(t.get("type") == "stop" for t in note.findall("tie"))
            if alter != expected and not tied_from_before:
                if accidental is None:
                    accidental = ET.Element("accidental")
                    _insert_child(note, accidental, after=_BEFORE_ACCIDENTAL)
                accidental.text = ACCIDENTAL_XML[alter]
            elif accidental is not None and accidental.get("cautionary") != "yes":
                note.remove(accidental)
            current[slot] = alter


#: Filhos de ``<note>`` que vêm antes de ``<accidental>`` (ordem do MusicXML).
_BEFORE_ACCIDENTAL = (
    "grace", "cue", "chord", "pitch", "unpitched", "rest", "duration", "tie",
    "instrument", "voice", "type", "dot",
)


def _insert_child(parent: ET.Element, child: ET.Element, after: tuple[str, ...]) -> None:
    """Insere ``child`` depois do último filho cujo nome está em ``after``."""
    index = 0
    for position, element in enumerate(parent):
        if element.tag in after:
            index = position + 1
    parent.insert(index, child)


def _set_duration(note: ET.Element, duration: int, note_type: str, dots: int) -> None:
    for tag in ("time-modification", "dot"):
        for child in note.findall(tag):
            note.remove(child)
    notations = note.find("notations")
    if notations is not None:
        for tuplet in notations.findall("tuplet"):
            notations.remove(tuplet)
        if not len(notations):
            note.remove(notations)
    element = note.find("duration")
    if element is None:
        element = ET.Element("duration")
        _insert_child(note, element, after=("grace", "cue", "chord", "pitch", "unpitched", "rest"))
    element.text = str(duration)
    type_element = note.find("type")
    if type_element is None:
        type_element = ET.Element("type")
        _insert_child(note, type_element, after=("duration", "tie", "instrument", "voice"))
    type_element.text = note_type
    position = list(note).index(type_element) + 1
    for _ in range(dots):
        note.insert(position, ET.Element("dot"))


def _set_pitch(note: ET.Element, step: str, alter: int, octave: int) -> None:
    rest = note.find("rest")
    if rest is not None:
        note.remove(rest)
    pitch = note.find("pitch")
    if pitch is None:
        pitch = ET.Element("pitch")
        _insert_child(note, pitch, after=("grace", "cue", "chord"))
    for child in list(pitch):
        pitch.remove(child)
    ET.SubElement(pitch, "step").text = step
    if alter:
        ET.SubElement(pitch, "alter").text = str(alter)
    ET.SubElement(pitch, "octave").text = str(octave)
    _drop_ties(note)


def _make_rest(note: ET.Element) -> None:
    pitch = note.find("pitch")
    if pitch is not None:
        index = list(note).index(pitch)
        note.remove(pitch)
        note.insert(index, ET.Element("rest"))
    for tag in ("accidental", "stem", "beam", "notations", "lyric", "tie", "notehead"):
        for child in note.findall(tag):
            note.remove(child)


def _drop_ties(note: ET.Element) -> None:
    """Ligadura de prolongamento entre alturas diferentes não faz sentido."""
    for tie in note.findall("tie"):
        note.remove(tie)
    notations = note.find("notations")
    if notations is not None:
        for tied in notations.findall("tied"):
            notations.remove(tied)
        if not len(notations):
            note.remove(notations)


def _drop_beams(measure: ET.Element, note: ET.Element) -> None:
    """Tira as barras de colcheia da voz no compasso (o desenho volta a usar bandeirolas).

    Mudar uma figura quebra o agrupamento; sem barras o Verovio desenha certo.
    """
    voice, staff = note.findtext("voice"), note.findtext("staff")
    for other in measure.findall("note"):
        if other.findtext("voice") == voice and other.findtext("staff") == staff:
            for beam in other.findall("beam"):
                other.remove(beam)
