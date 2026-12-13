"""Gera partituras de teste com gabarito conhecido.

Para cada exemplo, escreve o MusicXML de referência (gabarito) e uma imagem
renderizada pelo Verovio. Rodar um motor de OMR sobre a imagem e comparar o
resultado com o gabarito mede a fidelidade de forma objetiva.

Uso:
    python tools/gerar_partituras_teste.py amostras/geradas

Requer: pip install -e .[dev]
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import resvg_py
from PIL import Image, ImageFilter
from music21 import chord, clef, instrument, key, layout, meter, note, stream, tempo, tie

from partituralab.render import new_toolkit


def _fill(part: stream.Stream, spec: str) -> None:
    """Preenche uma parte a partir de um texto compacto.

    Compassos separados por "|". Cada evento é ALTURA:DURAÇÃO, onde ALTURA pode
    ser uma nota (C4, F#5, B-3), um acorde (C4+E4+G4) ou R (pausa), e DURAÇÃO
    está em semínimas (1 = semínima, 0.5 = colcheia, 1.5 = semínima pontuada).
    Um "~" no fim liga a nota à seguinte.
    """
    pending_tie = False
    for number, bar in enumerate(spec.split("|"), start=1):
        measure = stream.Measure(number=number)
        for token in bar.split():
            tied = token.endswith("~")
            pitch, dur = token.rstrip("~").split(":")
            ql = float(dur)
            if pitch == "R":
                element = note.Rest(quarterLength=ql)
            elif "+" in pitch:
                element = chord.Chord(pitch.split("+"), quarterLength=ql)
            else:
                element = note.Note(pitch, quarterLength=ql)
            if pending_tie and not element.isRest:
                element.tie = tie.Tie("stop")
            if tied:
                element.tie = tie.Tie("start")
            pending_tie = tied
            measure.append(element)
        part.append(measure)


def _part(spec: str, inst, ts: str, ks: int, cls=stream.Part, staff_clef=None) -> stream.Part:
    p = cls()
    p.insert(0, inst)
    _fill(p, spec)
    first = p.getElementsByClass(stream.Measure)[0]
    first.insert(0, staff_clef if staff_clef is not None else clef.TrebleClef())
    first.insert(0, meter.TimeSignature(ts))
    first.insert(0, key.KeySignature(ks))
    return p


def melodia_simples() -> stream.Score:
    spec = (
        "C4:1 D4:1 E4:1 F4:1|G4:2 E4:2|A4:0.5 G4:0.5 F4:0.5 E4:0.5 D4:2|C4:1.5 D4:0.5 E4:2|"
        "R:1 G4:1 G4:1 A4:1|B4:1 C5:1 D5:2|C5:1 B4:1 A4:1 G4:1|C5:4"
    )
    s = stream.Score()
    p = _part(spec, instrument.Flute(), "4/4", 0)
    p.getElementsByClass(stream.Measure)[0].insert(0, tempo.MetronomeMark(number=96))
    s.insert(0, p)
    return s


def piano_sol_maior() -> stream.Score:
    rh = (
        "D5:1 B4:1 G4:1|A4:2 F#4:1|G4:1 B4:1 D5:1|E5:3|"
        "D5:0.5 C5:0.5 B4:1 A4:1|G4:1 A4:1 B4:1|A4:1 F#4:1 D4:1|G4:3"
    )
    lh = (
        "G2:1 B2+D3:1 B2+D3:1|D3:1 F#3+A3:1 F#3+A3:1|G2:1 B2+D3:1 B2+D3:1|C3:1 E3+G3:1 E3+G3:1|"
        "G2:1 B2+D3:1 B2+D3:1|E3:1 G3+B3:1 G3+B3:1|D3:1 F#3+C4:1 F#3+C4:1|G2+D3:3"
    )
    s = stream.Score()
    upper = _part(rh, instrument.Piano(), "3/4", 1, stream.PartStaff)
    lower = _part(lh, instrument.Piano(), "3/4", 1, stream.PartStaff, clef.BassClef())
    s.insert(0, upper)
    s.insert(0, lower)
    s.insert(0, layout.StaffGroup([upper, lower], symbol="brace", barTogether=True))
    return s


def modulacao() -> stream.Score:
    spec = (
        "D4:1 F#4:1 A4:1 D5:1|C#5:1 B4:1 A4:2|G4:0.5 F#4:0.5 E4:1 A4:2~|A4:2 R:2|"
        "B-4:1 D5:1 F5:1 D5:1|E-5:1 C5:1 A4:2|B-4:0.5 C5:0.5 D5:1 C5:1 A4:1|B-4:4"
    )
    s = stream.Score()
    p = _part(spec, instrument.Violin(), "4/4", 2)
    # Modulação: muda a armadura para Si bemol maior no compasso 5
    p.getElementsByClass(stream.Measure)[4].insert(0, key.KeySignature(-2))
    s.insert(0, p)
    return s


def trio() -> stream.Score:
    flute = "C5:1.5 A4:1.5|B-4:0.5 A4:0.5 G4:0.5 F4:1.5|G4:1.5 C5:1.5|F5:3"
    violin = "A4:1.5 F4:1.5|G4:1.5 C4:1.5|E4:1.5 G4:1.5|A4:3"
    cello = "F3:1.5 F3:1.5|C3:1.5 A2:1.5|C3:1.5 C3:1.5|F2:3"
    s = stream.Score()
    s.insert(0, _part(flute, instrument.Flute(), "6/8", -1))
    s.insert(0, _part(violin, instrument.Violin(), "6/8", -1))
    s.insert(0, _part(cello, instrument.Violoncello(), "6/8", -1, staff_clef=clef.BassClef()))
    return s


EXAMPLES = {
    "01_melodia_simples": melodia_simples,
    "02_piano_sol_maior": piano_sol_maior,
    "03_modulacao": modulacao,
    "04_trio": trio,
}


def render(musicxml: Path, png: Path, pdf: Path | None = None) -> None:
    """Renderiza com Verovio (SVG) e rasteriza com resvg (wheel pronto no Windows).

    O PDF, quando pedido, contém a imagem da página, como um PDF escaneado.
    """
    tk = new_toolkit()
    # Página A4 a ~300 dpi, escala próxima de uma partitura impressa
    tk.setOptions({"pageWidth": 2100, "pageHeight": 2970, "scale": 45, "adjustPageHeight": True,
                   "header": "none", "footer": "none"})
    tk.loadFile(str(musicxml))
    svg = tk.renderToSVG(1)
    png.write_bytes(bytes(resvg_py.svg_to_bytes(svg_string=svg, width=2480, background="white")))
    if pdf is not None:
        with Image.open(png) as img:
            img.convert("RGB").save(pdf, resolution=300)


def degrade(png: Path, out: Path, seed: int = 0) -> None:
    """Simula uma foto/escaneamento ruim: leve rotação, desfoque, ruído e JPEG."""
    rng = np.random.default_rng(seed)
    with Image.open(png) as img:
        img = img.convert("L")
        img = img.rotate(1.5, resample=Image.BICUBIC, expand=True, fillcolor=255)
        img = img.resize((img.width * 2 // 3, img.height * 2 // 3), Image.BILINEAR)
        img = img.filter(ImageFilter.GaussianBlur(1.0))
        pixels = np.asarray(img, dtype=np.int16)
        pixels = pixels + rng.normal(0, 18, pixels.shape).astype(np.int16) - 25  # ruído + papel acinzentado
        Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8)).save(out, quality=70)


def main(outdir: str = "amostras/geradas") -> None:
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    for name, build in EXAMPLES.items():
        score = build()
        score.metadata = None
        ref = out / f"{name}.gabarito.musicxml"
        score.write("musicxml", fp=str(ref))
        render(ref, out / f"{name}.png", out / f"{name}.pdf" if name == "04_trio" else None)
        # Versão "foto ruim" com o mesmo gabarito
        degraded = out / f"{name}_foto.gabarito.musicxml"
        degraded.write_bytes(ref.read_bytes())
        degrade(out / f"{name}.png", out / f"{name}_foto.jpg")
        print(f"ok {name}")


if __name__ == "__main__":
    main(*sys.argv[1:])
