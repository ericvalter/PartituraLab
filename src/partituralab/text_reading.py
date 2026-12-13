"""Lê textos da imagem que o motor de OMR ignora (por enquanto, o andamento).

Usa o RapidOCR, que já vem instalado como dependência do homr. Se ele não
estiver disponível, as funções devolvem ``None`` e o resto do fluxo segue.
"""

from __future__ import annotations

import re
from pathlib import Path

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


def _ocr_lines(image: Path) -> list[tuple[str, float]]:
    try:
        from PIL import Image
        from rapidocr import RapidOCR
    except ImportError:
        return []
    height = Image.open(image).height
    result = RapidOCR()(str(image))
    if not result.txts:
        return []
    lines = [(text, float(box[0][1]) / height) for box, text in zip(result.boxes, result.txts)]
    return sorted(lines, key=lambda line: line[1])
