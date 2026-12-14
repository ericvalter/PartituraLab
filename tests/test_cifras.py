"""Cifras: OCR -> acorde -> compasso/tempo -> ``<harmony>`` no MusicXML, medidas no hino 392.

``dados/bem-junto-a-cristo.cifras-leitura.json`` guarda o que o homr (pautas, barras,
notas) e o RapidOCR (textos acima da pauta) acharam na imagem, para o teste rodar
sem motor e sem a imagem; ``bem-junto-a-cristo.cifras.json`` é o gabarito feito à mão.
"""

import json
from pathlib import Path

import pytest

from partituralab.analysis import load_score, summarize, summarize_file
from partituralab.chords import (
    TextBox,
    add_chord_symbols,
    chord_marks,
    flat_letters,
    from_figure,
    measure_infos,
    parse_chord,
    place_marks,
    to_figure,
)
from partituralab.compare import compare
from partituralab.page_layout import Staff, System, group_systems
from partituralab.pipeline import postprocess, system_layout
from partituralab.render import _plain_accidentals

DADOS = Path(__file__).parent / "dados"
HOMR = DADOS / "bem-junto-a-cristo.homr.musicxml"
GABARITO = DADOS / "bem-junto-a-cristo.gabarito.musicxml"
LEITURA = json.loads((DADOS / "bem-junto-a-cristo.cifras-leitura.json").read_text(encoding="utf-8"))
CIFRAS = [tuple(c) for c in json.loads((DADOS / "bem-junto-a-cristo.cifras.json").read_text(encoding="utf-8"))["cifras"]]
RE_BEMOL = flat_letters(-5)  # BEADG


@pytest.mark.parametrize(
    ("lido", "bemois", "cifra"),
    [
        ("Ab", "", "Ab"),
        ("Blm", "", "Bbm"),  # ♭ lido como "l"
        ("06", RE_BEMOL, "Db"),  # Ré lido como zero, ♭ como 6
        ("D6", RE_BEMOL, "Db"),  # em Ré♭ maior, "D6" é Ré bemol
        ("D6", "", "D6"),  # sem bemol na armadura, é Ré com sexta
        ("Eb7", "", "Eb7"),
        ("Ab/C", "", "Ab/C"),
        ("A5-", "", "A(b5)"),
        ("Gb9+", "", "Gb9"),  # o "+" é do "11+" escrito em cima
        ("C#m7", "", "C#m7"),
        ("Fmaj7", "", "Fmaj7"),
    ],
)
def test_texto_do_ocr_vira_cifra(lido, bemois, cifra):
    assert parse_chord(lido, bemois).text == cifra


@pytest.mark.parametrize("lido", ["=92", "L47", "Bem", "Sim,", "Cris-to", "90", "", "Ab/Cm"])
def test_texto_que_nao_e_cifra(lido):
    assert parse_chord(lido, RE_BEMOL) is None


def test_cifras_empilhadas_viram_uma_so():
    def caixa(texto, x0, y0, alt=None):
        return TextBox(texto, x0, y0, x0 + 18, y0 + 14, alt)

    caixas = [
        caixa("Ab", 210, 78), caixa("C", 212, 92),  # baixo invertido: Ab/C
        caixa("11+", 259, 415), caixa("699", 247, 422, alt="Gb9"),  # Gb9(#11)
        caixa("7", 302, 584), caixa("A5-", 293, 592),  # A7(b5)
        caixa("Gb", 400, 90),
    ]
    marcas = chord_marks(caixas, 0, RE_BEMOL)
    assert [m.text for m in marcas] == ["Ab/C", "Gb9(#11)", "A7(b5)", "Gb"]


def test_grafia_do_music21_ida_e_volta():
    assert to_figure("Ab/C") == "A-/C" and to_figure("Gb9(#11)") == "G-9#11"
    assert from_figure("A-/C") == "Ab/C" and from_figure("G-9 add #11") == "Gb9(#11)"


def _cifras_do_hino():
    score, _ = postprocess(load_score(HOMR))
    sistemas = [System(**s) for s in LEITURA["sistemas"]]
    infos = measure_infos(score)
    _, por_sistema = system_layout(HOMR)
    linhas, inicio = [], 1
    for quantos in por_sistema:
        linhas.append([infos[n] for n in range(inicio, inicio + quantos)])
        inicio += quantos
    marcadas = []
    for indice, textos in enumerate(LEITURA["textos"]):
        caixas = [TextBox(**t) for t in textos]
        marcadas += place_marks(chord_marks(caixas, indice, RE_BEMOL), sistemas, linhas)
    return score, marcadas


def test_hino_cifras_no_compasso_e_tempo_certos():
    _, lidas = _cifras_do_hino()
    lidas = [(c.measure, c.offset, c.text) for c in lidas]
    posicoes = {(m, float(t)) for m, t, _ in CIFRAS}
    assert {(m, t) for m, t, _ in lidas} == posicoes  # todas as 34 achadas, no tempo certo
    certas = set(lidas) & {(m, float(t), c) for m, t, c in CIFRAS}
    # Erros da imagem pequena (565 px): c. 11 "Ab7/E" (perdeu o ♭ do baixo) e
    # c. 19 "Ab" (o OCR não achou o "Db" de cima de "Db/Ab").
    assert len(certas) >= 32


def test_cifras_gravadas_no_musicxml_sem_mexer_nas_notas(tmp_path):
    score, lidas = _cifras_do_hino()
    assert add_chord_symbols(score, lidas) == len(lidas)
    saida = tmp_path / "hino.musicxml"
    score.write("musicxml", fp=str(saida))
    assert saida.read_text(encoding="utf-8").count("<harmony") == len(lidas)

    resumo = summarize_file(saida)
    assert resumo.chords[:3] == summarize(score, estimate_key=False).chords[:3]
    assert [(c.measure, c.offset, c.text) for c in resumo.chords[:2]] == [(1, 0.0, "Db"), (2, 0.0, "Ab/C")]
    f = compare(summarize_file(GABARITO), resumo)  # cifra não vira nota
    assert f.expected_events == f.recognized_events == 196 and f.rhythm_accuracy == 1.0


def test_layout_do_musicxml_bruto():
    assert system_layout(HOMR) == (2, [5, 5, 5, 5])


def test_pautas_viram_sistemas_na_escala_da_imagem():
    pautas = [
        Staff(top=100.0 + 300 * i, unit=20.0, start=50.0, barlines=[400.0, 800.0], notes=[100.0, 104.0, 500.0])
        for i in range(4)
    ]
    sistemas = group_systems(pautas, 2, to_image=lambda p: (p[0] / 2, p[1] / 2))
    assert len(sistemas) == 2
    assert sistemas[1].top == 350.0 and sistemas[0].unit == 10.0
    assert sistemas[0].barlines == [200.0, 400.0]
    assert sistemas[0].columns == [pytest.approx(51.0), 250.0]  # 100 e 104 (x/2) são a mesma coluna
    assert group_systems(pautas[:3], 2) is None


def test_bemol_das_cifras_desenhado_sem_fonte_musical():
    svg = '<tspan font-family="Leipzig" font-size="720px"></tspan>'
    assert _plain_accidentals(svg) == '<tspan font-size="403px">♭</tspan>'
