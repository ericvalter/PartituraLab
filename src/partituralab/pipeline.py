"""Fluxo completo: PDF/imagem -> páginas -> OMR -> MusicXML único -> resumo."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from music21 import stream, tempo

from .editing import ScoreEditor, ensure_note_ids
from .analysis import load_score, merge_pages, summarize
from .ingest import load_pages
from .model import ScoreSummary
from .omr import get_engine
from .text_reading import read_tempo
from .voices import looks_like_choir, split_voices

#: Nome que o homr dá a toda parte; não é um nome lido da partitura.
PLACEHOLDER_NAMES = {"Voice"}


# Pesos das etapas em % do total (a leitura do motor domina o tempo).
_PREPARED = 3
_OMR_DONE = 82
_VOICES = 84
_TEMPO = 96  # o OCR do andamento leva ~3 s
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


def rename_parts(recognition: Recognition, names: list[str]) -> Recognition:
    """Troca os nomes das partes no MusicXML e refaz o resumo (nomes vazios ficam como estão)."""
    editor = ScoreEditor(recognition.musicxml, recognition.summary_json, recognition.summary.warnings)
    editor.rename_parts(names)
    return Recognition(recognition.musicxml, recognition.summary_json, editor.summary())
