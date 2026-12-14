"""Fluxo completo: PDF/imagem -> páginas -> OMR -> MusicXML único -> resumo."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .analysis import load_score, merge_pages, summarize
from .ingest import load_pages
from .model import ScoreSummary
from .omr import get_engine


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
    musicxml = outdir / f"{source.stem}.{engine_name}.musicxml"
    score.write("musicxml", fp=str(musicxml))

    summary = summarize(score)
    summary_json = outdir / f"{source.stem}.{engine_name}.resumo.json"
    summary.save_json(summary_json)
    return Recognition(musicxml, summary_json, summary)
