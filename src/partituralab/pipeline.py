"""Fluxo completo: PDF/imagem -> páginas -> OMR -> MusicXML único -> resumo."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from music21 import stream, tempo

from .editing import ScoreEditor, ensure_note_ids
from .analysis import load_score, merge_pages, summarize
from .chords import add_chord_symbols, chord_marks, flat_letters, key_fifths, measure_infos, place_marks
from .ingest import load_pages
from .model import ScoreSummary
from .omr import get_engine
from .page_layout import read_systems
from .text_reading import chord_boxes, read_tempo
from .voices import looks_like_choir, split_voices

#: Nome que o homr dá a toda parte; não é um nome lido da partitura.
PLACEHOLDER_NAMES = {"Voice"}


# Pesos das etapas em % do total (a leitura do motor domina o tempo).
_PREPARED = 3
_OMR_DONE = 82
_VOICES = 84
_TEMPO = 90  # o OCR da página leva ~3 s
_CHORDS = 97  # pautas do cache do homr (~1 s) + releitura de cada cifra
_WRITING = 98


class _Percent:
    """Repassa a porcentagem só quando ela sobe (evita sinais repetidos para a janela)."""

    def __init__(self, callback: Callable[[int], None] | None):
        self.callback = callback
        self.last = -1

    def __call__(self, value: float) -> None:
        value = max(0, min(100, int(value)))
        if self.callback is not None and value > self.last:
            self.last = value
            self.callback(value)


@dataclass
class Recognition:
    musicxml: Path
    summary_json: Path
    summary: ScoreSummary


def recognize(
    source: str | Path,
    outdir: str | Path,
    engine_name: str = "homr",
    progress: Callable[[str], None] | None = None,
    percent: Callable[[int], None] | None = None,
) -> Recognition:
    """Reconhece ``source``. ``progress`` recebe mensagens; ``percent``, quanto já foi feito (0-100)."""
    report = progress or (lambda _message: None)
    done = _Percent(percent)
    done(0)
    source = Path(source)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    engine = get_engine(engine_name)
    work = outdir / f"_trabalho_{engine_name}"

    pages: list[Path] = []
    if engine.reads_pdf:
        report(f"Reconhecendo com {engine_name}...")
        xml_files = [engine.recognize(source, work, progress=lambda f: done(f * _OMR_DONE))]
    else:
        report("Preparando páginas...")
        pages = load_pages(source, work / "paginas")
        done(_PREPARED)
        xml_files = []
        share = (_OMR_DONE - _PREPARED) / len(pages)
        for index, page in enumerate(pages):
            report(f"Reconhecendo página {index + 1} de {len(pages)} com {engine_name}...")
            start = _PREPARED + share * index
            xml_files.append(
                engine.recognize(page, work / page.stem, progress=lambda f, s=start: done(s + share * f))
            )

    report("Analisando o resultado...")
    done(_OMR_DONE)
    score = merge_pages([load_score(x) for x in xml_files])
    score, warnings = postprocess(score, pages[0] if pages else None, report, done)
    if pages and engine_name == "homr":
        report("Lendo as cifras...")
        try:
            warnings += read_chords(score, [x.parent / p.name for x, p in zip(xml_files, pages)], xml_files)
        except Exception as error:  # cifra é extra: um erro aqui não pode perder a leitura das notas
            warnings.append(f"Cifras não lidas ({error}).")
    done(_CHORDS)
    done(_WRITING)
    musicxml = outdir / f"{source.stem}.{engine_name}.musicxml"
    score.write("musicxml", fp=str(musicxml))
    ensure_note_ids(musicxml)  # o app usa os ids para saber em que nota o usuário clicou

    summary = summarize(score)
    summary.warnings = warnings
    summary_json = outdir / f"{source.stem}.{engine_name}.resumo.json"
    summary.save_json(summary_json)
    done(100)
    return Recognition(musicxml, summary_json, summary)


def postprocess(
    score: stream.Score,
    first_page: Path | None = None,
    progress: Callable[[str], None] | None = None,
    percent: Callable[[float], None] | None = None,
) -> tuple[stream.Score, list[str]]:
    """Completa o que o motor não faz: separa vozes, nomeia partes e lê o andamento."""
    report = progress or (lambda _message: None)
    done = percent or (lambda _value: None)
    warnings: list[str] = []

    if looks_like_choir(score):
        report("Separando as vozes...")
        split = split_voices(score)
        done(_VOICES)
        score = split.score
        for staff, number in split.unsplit_measures:
            warnings.append(f"Compasso {number} ({staff}): vozes não separadas, conferir.")
    else:
        for index, part in enumerate(score.parts, start=1):
            if not part.partName or part.partName in PLACEHOLDER_NAMES:
                part.partName = f"Parte {index}"

    has_tempo = bool(score.recurse().getElementsByClass(tempo.MetronomeMark))
    if not has_tempo and first_page is not None and score.parts:
        report("Lendo o andamento...")
        bpm = read_tempo(first_page)
        done(_TEMPO)
        first_measure = score.parts[0].getElementsByClass(stream.Measure).first()
        if bpm and first_measure is not None:
            first_measure.insert(0, tempo.MetronomeMark(number=bpm))
    return score, warnings


def read_chords(score: stream.Score, page_images: list[Path], page_xmls: list[Path]) -> list[str]:
    """Lê as cifras de cada página e grava no ``score``; devolve avisos.

    ``page_images`` são as imagens que o homr leu (com o cache dele ao lado) e
    ``page_xmls``, o MusicXML bruto de cada página, que diz quantos compassos há
    em cada sistema e quantas pautas cada sistema tem.
    """
    infos = measure_infos(score)
    numbers = [m.number for m in score.parts[0].getElementsByClass(stream.Measure)] if score.parts else []
    flats = flat_letters(key_fifths(score))
    warnings: list[str] = []
    placed = []
    for page_number, (image, xml) in enumerate(zip(page_images, page_xmls), start=1):
        staves, counts = system_layout(xml)
        systems = read_systems(image, staves)
        if systems is None or len(systems) != len(counts):
            warnings.append(f"Página {page_number}: não deu para localizar as pautas; cifras não lidas.")
            numbers = numbers[sum(counts):]
            continue
        rows = []
        for count in counts:
            rows.append([infos[n] for n in numbers[:count] if n in infos])
            numbers = numbers[count:]
        for index, boxes in enumerate(chord_boxes(image, systems)):
            placed += place_marks(chord_marks(boxes, index, flats), systems, rows)
    add_chord_symbols(score, placed)
    return warnings


def system_layout(musicxml: Path) -> tuple[int, list[int]]:
    """Pautas por sistema e compassos em cada sistema, lidos do MusicXML bruto do motor."""
    root = ET.parse(musicxml).getroot()
    parts = root.findall("part")
    staves = sum(max((int(s.text or 1) for s in p.iter("staves")), default=1) for p in parts)
    counts: list[int] = []
    for measure in parts[0].findall("measure") if parts else []:
        new_system = any(p.get("new-system") == "yes" for p in measure.findall("print"))
        if new_system or not counts:
            counts.append(0)
        counts[-1] += 1
    return staves, counts


def rename_parts(recognition: Recognition, names: list[str]) -> Recognition:
    """Troca os nomes das partes no MusicXML e refaz o resumo (nomes vazios ficam como estão)."""
    editor = ScoreEditor(recognition.musicxml, recognition.summary_json, recognition.summary.warnings)
    editor.rename_parts(names)
    return Recognition(recognition.musicxml, recognition.summary_json, editor.summary())
