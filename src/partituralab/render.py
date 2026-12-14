"""Desenha um MusicXML como imagens de página (Verovio + resvg).

Usado pelo app para mostrar a partitura reconhecida ao lado da original.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_WIDTH = 2000  # largura em pixels de cada página renderizada


@dataclass
class RenderedPage:
    """Uma página desenhada e onde ficou cada nota/pausa (id -> centro em pixels)."""

    png: bytes
    width: int
    height: int
    notes: dict[str, tuple[float, float]] = field(default_factory=dict)


def render_pages(musicxml: str | Path, width: int = DEFAULT_WIDTH) -> list[bytes]:
    """Devolve uma imagem PNG (bytes) por página da partitura."""
    return [page.png for page in render_layout(musicxml, width)]


# Acidentes que o Verovio escreve nas cifras com a fonte musical (SMuFL). O resvg não lê
# a fonte embutida no CSS do Verovio e desenharia quadradinhos; trocamos por ♭/♯ comuns.
_SMUFL_TEXT = {  # figbass* (U+EA63..EA67), que o Verovio usa nas cifras, e accidental* (U+E260..E264)
    "\uea63": "𝄫", "\uea64": "♭", "\uea65": "♮", "\uea66": "♯", "\uea67": "𝄪",
    "\ue260": "♭", "\ue261": "♮", "\ue262": "♯", "\ue263": "𝄪", "\ue264": "𝄫",
}  # fmt: skip
_SMUFL_TSPAN = re.compile(
    r'<tspan font-family="[^"]+" font-size="(\d+)px">([\uea63-\uea67\ue260-\ue264]+)</tspan>'
)


def _plain_accidentals(svg: str) -> str:
    def plain(match: re.Match) -> str:
        size = int(int(match.group(1)) * 0.56)  # a fonte musical é desenhada bem maior que o texto
        text = "".join(_SMUFL_TEXT[c] for c in match.group(2))
        return f'<tspan font-size="{size}px">{text}</tspan>'

    return _SMUFL_TSPAN.sub(plain, svg)


def new_toolkit():
    """Toolkit do Verovio que funciona em qualquer thread.

    O Verovio guarda as fontes (Bravura etc.) por thread e só as carrega
    sozinho na thread que importou o módulo. O app importa na thread de
    reconhecimento e depois desenha as correções na thread da janela; sem
    apontar as fontes de novo, o ``loadData`` falha ("font resources are not
    available"). Por isso sempre indicamos a pasta de recursos explicitamente.
    """
    import verovio

    tk = verovio.toolkit(False)  # False: não tenta carregar as fontes pelo caminho padrão
    resources = Path(verovio.__file__).parent / "data"
    if not tk.setResourcePath(str(resources)):
        raise RuntimeError(f"Fontes do Verovio não encontradas em {resources}")
    return tk


def render_layout(musicxml: str | Path, width: int = DEFAULT_WIDTH) -> list[RenderedPage]:
    """Desenha as páginas e guarda a posição de cada ``<note id=...>`` do MusicXML."""
    import resvg_py

    tk = new_toolkit()
    tk.setOptions(
        {
            "pageWidth": 2100,
            "pageHeight": 2970,
            "scale": 40,
            "adjustPageHeight": True,
            "header": "none",
            "footer": "none",
            "breaks": "auto",
        }
    )
    # loadData em vez de loadFile: no Windows o loadFile do Verovio falha com
    # caminhos como C:\Users\...\Temp\...; ler o texto em Python evita isso.
    # utf-8-sig descarta um BOM, se houver; inputFrom evita a detecção automática de formato.
    data = Path(musicxml).read_text(encoding="utf-8-sig")
    tk.setInputFrom("musicxml")
    if not tk.loadData(data):
        log = (tk.getLog() or "").strip()
        detail = f" ({log[-300:]})" if log else ""
        raise ValueError(f"O Verovio não conseguiu desenhar {Path(musicxml).name}{detail}")
    pages = []
    for number in range(1, tk.getPageCount() + 1):
        svg = _plain_accidentals(tk.renderToSVG(number))
        png = bytes(resvg_py.svg_to_bytes(svg_string=svg, width=width, background="white"))
        positions, height = note_positions(svg, width)
        pages.append(RenderedPage(png, width, height, positions))
    return pages


_SVG = "{http://www.w3.org/2000/svg}"
_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_TRANSLATE = re.compile(r"translate\(\s*(-?[\d.]+)[ ,]+(-?[\d.]+)\s*\)")
#: Meia largura aproximada de uma cabeça de nota, em unidades do Verovio.
_NOTEHEAD_HALF_WIDTH = 120


def note_positions(svg: str, width: int) -> tuple[dict[str, tuple[float, float]], int]:
    """Centro de cada nota/pausa no PNG de largura ``width``, e a altura do PNG.

    O Verovio desenha cada nota como ``<g id=... class="note">`` com a cabeça
    num ``<use transform="translate(x, y)">`` dentro de um ``<svg viewBox>``
    interno com margem ``translate`` na ``page-margin``.
    """
    root = ET.fromstring(svg)
    inner = root.find(f"{_SVG}svg")
    outer_w = float(root.get("width", "0").removesuffix("px"))
    outer_h = float(root.get("height", "0").removesuffix("px"))
    if inner is None or not outer_w:
        return {}, 0
    box = [float(v) for v in inner.get("viewBox", "").split()]
    scale = width / box[2]
    margin_x = margin_y = 0.0
    margin = inner.find(f".//{_SVG}g[@class='page-margin']")
    if margin is not None and (found := _TRANSLATE.search(margin.get("transform", ""))):
        margin_x, margin_y = float(found.group(1)), float(found.group(2))

    positions = {}
    for group in root.iter(f"{_SVG}g"):
        if group.get("class") not in ("note", "rest") or not group.get("id"):
            continue
        for use in group.iter(f"{_SVG}use"):
            found = _TRANSLATE.search(use.get("transform", ""))
            if found and use.get(_XLINK_HREF):
                x = float(found.group(1)) + margin_x + _NOTEHEAD_HALF_WIDTH
                y = float(found.group(2)) + margin_y
                if group.get("class") == "rest":
                    y -= _NOTEHEAD_HALF_WIDTH  # o símbolo da pausa sobe a partir da base
                positions[group.get("id")] = (x * scale, y * scale)
                break
    return positions, round(width * outer_h / outer_w)


MAJOR_KEYS = {
    -7: "Dó♭ maior", -6: "Sol♭ maior", -5: "Ré♭ maior", -4: "Lá♭ maior", -3: "Mi♭ maior",
    -2: "Si♭ maior", -1: "Fá maior", 0: "Dó maior", 1: "Sol maior", 2: "Ré maior",
    3: "Lá maior", 4: "Mi maior", 5: "Si maior", 6: "Fá♯ maior", 7: "Dó♯ maior",
}
MINOR_KEYS = {
    -7: "Lá♭ menor", -6: "Mi♭ menor", -5: "Si♭ menor", -4: "Fá menor", -3: "Dó menor",
    -2: "Sol menor", -1: "Ré menor", 0: "Lá menor", 1: "Mi menor", 2: "Si menor",
    3: "Fá♯ menor", 4: "Dó♯ menor", 5: "Sol♯ menor", 6: "Ré♯ menor", 7: "Lá♯ menor",
}


def describe_key_signature(fifths: int) -> str:
    """Ex.: 2 -> '2 sustenidos (Ré maior / Si menor)'."""
    if fifths == 0:
        accidentals = "sem acidentes"
    else:
        count = abs(fifths)
        kind = "sustenido" if fifths > 0 else "bemol"
        plural = {"sustenido": "sustenidos", "bemol": "bemóis"}[kind]
        accidentals = f"{count} {kind if count == 1 else plural}"
    return f"{accidentals} ({MAJOR_KEYS.get(fifths, '?')} / {MINOR_KEYS.get(fifths, '?')})"
