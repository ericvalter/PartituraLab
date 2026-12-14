"""Lê textos da imagem que o motor de OMR ignora: andamento e cifras (a letra não).

Usa o RapidOCR, que já vem instalado como dependência do homr. Se ele não
estiver disponível, as funções devolvem ``None`` (ou nada) e o resto do fluxo segue.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .chords import TextBox
from .page_layout import System

# "♩ = 92", "J=92", "=92" (o OCR costuma perder a figura da nota).
_METRONOME = re.compile(r"^\W{0,2}[A-Za-z]?\s*[=＝]\s*(\d{2,3})\s*$")
_TOP_FRACTION = 0.4  # a indicação de andamento fica no alto da página


def parse_tempo(lines: list[tuple[str, float]]) -> float | None:
    """Acha a marcação de metrônomo em ``(texto, altura relativa 0..1)``."""
    for text, y in lines:
        match = _METRONOME.match(text.strip())
        if match and y <= _TOP_FRACTION and 30 <= int(match.group(1)) <= 300:
            return float(match.group(1))
    return None


def read_tempo(image: str | Path) -> float | None:
    """Andamento em semínimas por minuto lido da imagem da página, ou ``None``."""
    lines = _ocr_lines(Path(image))
    return parse_tempo(lines) if lines else None


# Faixa das cifras: de ~7 espaços de pauta acima da linha de cima até a própria linha.
_CHORD_BAND = 7.0
_CHORD_MAX_WIDTH = 9.0  # em espaços de pauta; textos mais largos são letra ou título


def chord_boxes(image: str | Path, systems: list[System]) -> list[list[TextBox]]:
    """Textos curtos logo acima da pauta de cima de cada sistema (candidatos a cifra).

    Cada texto vem com uma segunda leitura (``alt``) do recorte ampliado, só com o
    reconhecedor: em imagens pequenas uma das duas costuma acertar o ♭.
    """
    image = Path(image)
    found: list[list[TextBox]] = [[] for _ in systems]
    for box in _ocr_boxes(image):
        y = (box.y0 + box.y1) / 2
        for index, system in enumerate(systems):
            if (
                system.top - _CHORD_BAND * system.unit <= y < system.top - 0.2 * system.unit
                and box.x1 - box.x0 <= _CHORD_MAX_WIDTH * system.unit
            ):
                found[index].append(box)
                break
    for boxes in found:
        for box in boxes:
            box.alt = _read_again(image, box)
    return found


def _ocr_lines(image: Path) -> list[tuple[str, float]]:
    boxes = _ocr_boxes(image)
    if not boxes:
        return []
    height = _image_size(image)[1]
    lines = [(box.text, box.y0 / height) for box in boxes]
    return sorted(lines, key=lambda line: line[1])


@lru_cache(maxsize=4)
def _ocr_result(image: Path, modified: float) -> tuple[tuple[str, float, float, float, float], ...]:
    try:
        from rapidocr import RapidOCR
    except ImportError:
        return ()
    # Flags explícitas: a instância é compartilhada e o RapidOCR guarda as da chamada anterior
    # (sem isso, depois de um _read_again a página inteira vinha sem caixas).
    result = _engine(RapidOCR)(str(image), use_det=True, use_cls=True, use_rec=True)
    if not result.txts:
        return ()
    return tuple(
        (text, float(box[:, 0].min()), float(box[:, 1].min()), float(box[:, 0].max()), float(box[:, 1].max()))
        for box, text in zip(result.boxes, result.txts)
    )


def _ocr_boxes(image: Path) -> list[TextBox]:
    """Todos os textos da página (o OCR roda uma vez só por arquivo para andamento e cifras)."""
    return [TextBox(*row) for row in _ocr_result(image, image.stat().st_mtime)]


def _read_again(image: Path, box: TextBox, zoom: int = 2) -> str | None:
    try:
        import numpy as np
        from PIL import Image
        from rapidocr import RapidOCR
    except ImportError:
        return None
    pad = 3
    with Image.open(image) as page:
        crop = page.convert("L").crop(
            (int(box.x0) - pad, int(box.y0) - pad, int(box.x1) + pad, int(box.y1) + pad)
        )
    crop = crop.resize((crop.width * zoom, crop.height * zoom), Image.LANCZOS)
    result = _engine(RapidOCR)(np.array(crop), use_det=False, use_cls=False)
    return result.txts[0] if result.txts else None


_ENGINES: dict[type, object] = {}


def _engine(cls):
    """Uma instância só do RapidOCR (carregar os modelos leva ~1 s)."""
    if cls not in _ENGINES:
        _ENGINES[cls] = cls()
    return _ENGINES[cls]


def _image_size(image: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(image) as page:
        return page.size
