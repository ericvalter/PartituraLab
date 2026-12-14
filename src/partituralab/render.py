"""Desenha um MusicXML como imagens de página (Verovio + resvg).

Usado pelo app para mostrar a partitura reconhecida ao lado da original.
"""

from __future__ import annotations

from pathlib import Path

DEFAULT_WIDTH = 2000  # largura em pixels de cada página renderizada


def new_toolkit():
    """Toolkit do Verovio que funciona em qualquer thread.

    O Verovio guarda as fontes (Bravura etc.) por thread e só as carrega
    sozinho na thread que importou o módulo. O app importa na thread de
    reconhecimento e depois desenha na thread da janela (ex.: ao renomear as
    vozes); sem apontar as fontes de novo, o ``loadData`` falha ("font
    resources are not available"). Por isso indicamos a pasta explicitamente.
    """
    import verovio

    tk = verovio.toolkit(False)  # False: não tenta carregar as fontes pelo caminho padrão
    resources = Path(verovio.__file__).parent / "data"
    if not tk.setResourcePath(str(resources)):
        raise RuntimeError(f"Fontes do Verovio não encontradas em {resources}")
    return tk


def render_pages(musicxml: str | Path, width: int = DEFAULT_WIDTH) -> list[bytes]:
    """Devolve uma imagem PNG (bytes) por página da partitura."""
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
    return [
        bytes(resvg_py.svg_to_bytes(svg_string=tk.renderToSVG(page), width=width, background="white"))
        for page in range(1, tk.getPageCount() + 1)
    ]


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
