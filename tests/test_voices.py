"""Separação de vozes e pós-processamento, medidos no hino 392 "Bem Junto a Cristo".

``dados/bem-junto-a-cristo.homr.musicxml`` é a saída real do homr (PC do Eric);
``dados/bem-junto-a-cristo.gabarito.musicxml`` foi transcrito à mão da imagem.
"""

from pathlib import Path

from music21 import chord, clef, meter, note, stream

from partituralab.analysis import load_score, summarize, summarize_file
from partituralab.compare import compare
from partituralab.pipeline import postprocess
from partituralab.text_reading import parse_tempo
from partituralab.voices import looks_like_choir, split_voices

DADOS = Path(__file__).parent / "dados"
HOMR = DADOS / "bem-junto-a-cristo.homr.musicxml"
GABARITO = DADOS / "bem-junto-a-cristo.gabarito.musicxml"


def test_hino_do_homr_vira_quatro_vozes_fieis_ao_gabarito():
    score, warnings = postprocess(load_score(HOMR))
    assert warnings == []
    recognized = summarize(score, estimate_key=False)
    assert [p.name for p in recognized.parts] == ["Soprano", "Contralto", "Tenor", "Baixo"]
    f = compare(summarize_file(GABARITO), recognized)
    assert f.instruments_ok and f.keys_ok and f.times_ok
    assert f.rhythm_accuracy == 1.0
    # Único erro do homr: c. 18, baixo no 3º tempo lido como Si em vez de Si dobrado bemol.
    assert f.expected_events == f.recognized_events == 196
    assert f.pitch_accuracy >= 0.99


def test_unissono_e_ritmos_diferentes_na_mesma_pauta():
    # c. 3 do hino, pauta de fá: tenor F3 Bb3 Bb3, baixo Bb2 Gb2 Gb2(colcheia) Bb2(colcheia)
    score = load_score(HOMR)
    split = split_voices(score).score
    tenor, baixo = split.parts[2], split.parts[3]

    def notas(part, number):
        m = part.measure(number)
        return [(n.nameWithOctave, n.quarterLength) for n in m.notes]

    assert notas(tenor, 3) == [("F3", 2.0), ("B-3", 1.0), ("B-3", 1.0)]
    assert notas(baixo, 3) == [("B-2", 2.0), ("G-2", 1.0), ("G-2", 0.5), ("B-2", 0.5)]
    # c. 12: tenor e baixo em uníssono (Lá bemol) nas duas vozes
    assert notas(tenor, 12) == notas(baixo, 12) == [("A-3", 4.0)]


def _duas_pautas(notas_sol, notas_fa) -> stream.Score:
    score = stream.Score()
    for cl, conteudo in ((clef.TrebleClef(), notas_sol), (clef.BassClef(), notas_fa)):
        part = stream.Part()
        m = stream.Measure(number=1)
        m.append([cl, meter.TimeSignature("4/4")])
        m.append(conteudo)
        part.append(m)
        score.insert(0, part)
    return score


def test_piano_com_acordes_cheios_nao_e_tratado_como_coral():
    acorde = lambda *p: chord.Chord(list(p), quarterLength=1)  # noqa: E731
    score = _duas_pautas(
        [acorde("C5", "E5", "G5") for _ in range(4)],
        [acorde("C3", "G3") for _ in range(4)],
    )
    assert not looks_like_choir(score)
    score, _ = postprocess(score)
    assert [p.partName for p in score.parts] == ["Parte 1", "Parte 2"]


def test_compasso_que_nao_cabe_em_duas_vozes_fica_inteiro_e_avisado():
    acorde = lambda *p: chord.Chord(list(p), quarterLength=1)  # noqa: E731
    score = _duas_pautas(
        [acorde("E4", "C5"), acorde("E4", "C5"), acorde("C4", "E4", "G4"), acorde("E4", "C5")],
        [acorde("C3", "G3") for _ in range(4)],
    )
    split = split_voices(score)
    assert split.unsplit_measures == [("Soprano/Contralto", 1)]
    soprano = split.score.parts[0].measure(1)
    assert len(soprano.recurse().notes) == 4  # nada se perde
    contralto = split.score.parts[1].measure(1)
    assert all(isinstance(n, note.Rest) for n in contralto.notesAndRests)


def test_le_andamento_do_texto_do_ocr():
    linhas = [("392", 0.04), ("Bem Junto a Cristo", 0.05), ("=92", 0.11), ("Db", 0.11)]
    assert parse_tempo(linhas) == 92.0
    assert parse_tempo([("♩ = 120", 0.1)]) == 120.0
    assert parse_tempo([("João 15:9", 0.95), ("=92", 0.9)]) is None  # rodapé não conta


def test_andamento_lido_nao_ganha_texto_inventado():
    from music21 import tempo

    score = load_score(HOMR)
    score.parts[0].getElementsByClass(stream.Measure).first().insert(0, tempo.MetronomeMark(number=92))
    assert [(t.bpm, t.text) for t in summarize(score, estimate_key=False).tempo_changes] == [(92.0, None)]


def test_usuario_renomeia_as_vozes(tmp_path):
    from partituralab.pipeline import Recognition, rename_parts

    score, _ = postprocess(load_score(HOMR))
    xml = tmp_path / "hino.musicxml"
    score.write("musicxml", fp=str(xml))
    rec = Recognition(xml, tmp_path / "hino.resumo.json", summarize(score, estimate_key=False))
    rec = rename_parts(rec, ["Voz & Cia", "", "Tenor", "Baixo"])
    assert [p.name for p in rec.summary.parts] == ["Voz & Cia", "Contralto", "Tenor", "Baixo"]
    assert [p.partName for p in load_score(xml).parts] == ["Voz & Cia", "Contralto", "Tenor", "Baixo"]
    assert rec.summary_json.exists()
    from partituralab.render import render_pages

    assert len(render_pages(xml, width=600)) == 1  # continua desenhável depois de renomear
