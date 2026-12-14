"""Fluxo completo: PDF/imagem -> páginas -> OMR -> MusicXML único -> resumo."""

from __future__ import annotations

import html
import re

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from music21 import stream, tempo

from .analysis import load_score, merge_pages, summarize
from .ingest import load_pages
from .model import ScoreSummary
from .omr import get_engine
from .text_reading import read_tempo
from .voices import looks_like_choir, split_voices

#: Nome que o homr dá a toda parte; não é um nome lido da partitura.
PLACEHOLDER_NAMES = {"Voice"}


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
) -> Recognition:
    """Reconhece ``source``. ``progress`` recebe mensagens de andamento."""
    report = progress or (lambda _message: None)
    source = Path(source)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    engine = get_engine(engine_name)
    work = outdir / f"_trabalho_{engine_name}"

    pages: list[Path] = []
    if engine.reads_pdf:
        report(f"Reconhecendo com {engine_name}...")
        xml_files = [engine.recognize(source, work)]
    else:
        report("Preparando páginas...")
        pages = load_pages(source, work / "paginas")
        xml_files = []
        for number, page in enumerate(pages, start=1):
            report(f"Reconhecendo página {number} de {len(pages)} com {engine_name}...")
            xml_files.append(engine.recognize(page, work / page.stem))

    report("Analisando o resultado...")
    score = merge_pages([load_score(x) for x in xml_files])
    score, warnings = postprocess(score, pages[0] if pages else None, report)
    musicxml = outdir / f"{source.stem}.{engine_name}.musicxml"
    score.write("musicxml", fp=str(musicxml))

    summary = summarize(score)
    summary.warnings = warnings
    summary_json = outdir / f"{source.stem}.{engine_name}.resumo.json"
    summary.save_json(summary_json)
    return Recognition(musicxml, summary_json, summary)


def postprocess(
    score: stream.Score,
    first_page: Path | None = None,
    progress: Callable[[str], None] | None = None,
) -> tuple[stream.Score, list[str]]:
    """Completa o que o motor não faz: separa vozes, nomeia partes e lê o andamento."""
    report = progress or (lambda _message: None)
    warnings: list[str] = []

    if looks_like_choir(score):
        report("Separando as vozes...")
        split = split_voices(score)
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
        first_measure = score.parts[0].getElementsByClass(stream.Measure).first()
        if bpm and first_measure is not None:
            first_measure.insert(0, tempo.MetronomeMark(number=bpm))
    return score, warnings


def rename_parts(recognition: Recognition, names: list[str]) -> Recognition:
    """Troca os nomes das partes no MusicXML e refaz o resumo (nomes vazios ficam como estão).

    Edita só os ``<part-name>`` do texto, sem reabrir e regravar com o music21,
    para o arquivo continuar idêntico ao que já foi desenhado com sucesso.
    """
    text = recognition.musicxml.read_text(encoding="utf-8-sig")
    names_iter = iter(names)

    def replace(match: re.Match) -> str:
        name = next(names_iter, "").strip()
        return f"{match.group(1)}{html.escape(name, quote=False)}{match.group(3)}" if name else match.group(0)

    text = _PART_NAME.sub(replace, text)
    recognition.musicxml.write_text(text, encoding="utf-8")
    summary = summarize(load_score(recognition.musicxml))
    summary.warnings = recognition.summary.warnings
    summary.save_json(recognition.summary_json)
    return Recognition(recognition.musicxml, recognition.summary_json, summary)


_PART_NAME = re.compile(r"(<part-name[^>]*>)(.*?)(</part-name>)", re.S)
