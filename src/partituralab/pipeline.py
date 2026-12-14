"""Fluxo completo: PDF/imagem -> páginas -> OMR -> MusicXML único -> resumo."""

from __future__ import annotations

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


def recognize(source: str | Path, outdir: str | Path, engine_name: str = "homr") -> Recognition:
    source = Path(source)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    engine = get_engine(engine_name)
    work = outdir / f"_trabalho_{engine_name}"

    if engine.reads_pdf:
        xml_files = [engine.recognize(source, work)]
    else:
        pages = load_pages(source, work / "paginas")
        xml_files = [engine.recognize(page, work / page.stem) for page in pages]

    score = merge_pages([load_score(x) for x in xml_files])
    musicxml = outdir / f"{source.stem}.{engine_name}.musicxml"
    score.write("musicxml", fp=str(musicxml))

    summary = summarize(score)
    summary_json = outdir / f"{source.stem}.{engine_name}.resumo.json"
    summary.save_json(summary_json)
    return Recognition(musicxml, summary_json, summary)
