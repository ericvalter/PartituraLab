"""Correção manual: edições no MusicXML, resumo refeito e desfazer."""

import shutil
from fractions import Fraction
from pathlib import Path

import pytest

from partituralab.analysis import load_score, summarize, summarize_file
from partituralab.compare import compare
from partituralab.editing import EditError, ScoreEditor, ensure_note_ids, key_alter
from partituralab.pipeline import postprocess

DADOS = Path(__file__).parent / "dados"

DUAS_VOZES = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>2</divisions><key><fifths>0</fifths></key>
        <time><beats>2</beats><beat-type>4</beat-type></time></attributes>
      <note><pitch><step>E</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><type>quarter</type></note>
      <note><pitch><step>F</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><type>quarter</type></note>
      <backup><duration>4</duration></backup>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>2</voice><type>half</type></note>
      <note><chord/><pitch><step>G</step><octave>4</octave></pitch><duration>4</duration><voice>2</voice><type>half</type></note>
    </measure>
  </part>
</score-partwise>
"""


@pytest.fixture
def hino(tmp_path):
    score, _warnings = postprocess(load_score(DADOS / "bem-junto-a-cristo.homr.musicxml"))
    path = tmp_path / "hino.musicxml"
    score.write("musicxml", fp=str(path))
    return ScoreEditor(path, tmp_path / "hino.resumo.json")


@pytest.fixture
def duas_vozes(tmp_path):
    path = tmp_path / "duas_vozes.musicxml"
    path.write_text(DUAS_VOZES, encoding="utf-8")
    return ScoreEditor(path)


def _notes(editor, part, measure):
    return [i for i in editor.note_ids() if editor.info(i).part_name == part and editor.info(i).measure == measure]


def test_corrigir_o_si_do_hino_chega_a_100_por_cento(hino):
    terceiro_tempo = _notes(hino, "Baixo", "18")[2]
    assert hino.info(terceiro_tempo).describe() == "Compasso 18 · Baixo · Si2 (semínima)"

    hino.set_pitch(terceiro_tempo, "B", -2, 2)

    gabarito = summarize_file(DADOS / "bem-junto-a-cristo.gabarito.musicxml")
    corrigido = summarize(load_score(hino.musicxml), estimate_key=False)
    assert compare(gabarito, corrigido).pitch_accuracy == 1.0
    resumo = hino.summary()
    assert [e.pitches for e in resumo.parts[3].events if e.measure == 18][2] == ("B--2",)
    assert '"B--2"' in hino.summary_json.read_text(encoding="utf-8")
    # O dobrado bemol aparece escrito; o do 4º tempo já vale pelo compasso.
    xml = hino.musicxml.read_text(encoding="utf-8")
    assert xml.count("<accidental>flat-flat</accidental>") == 1


def test_desfazer_e_refazer(hino):
    nota = _notes(hino, "Soprano", "1")[0]
    original = hino.musicxml.read_bytes()
    hino.change(nota, pitch=("C", 1, 5), duration=("half", 1))
    assert hino.info(nota).describe().endswith("Dó♯5 (mínima pontuada)")
    hino.undo()
    assert hino.musicxml.read_bytes() == original
    assert hino.can_redo()
    hino.redo()
    assert hino.info(nota).alter == 1


def test_figura_muda_e_o_compasso_avisa_que_sobrou(hino):
    nota = _notes(hino, "Tenor", "2")[0]
    assert hino.measure_fill(nota) == (Fraction(4), Fraction(4))
    hino.set_duration(nota, "half", 1)
    filled, expected = hino.measure_fill(nota)
    assert filled - expected == Fraction(1)


def test_pausa_inserir_e_apagar(hino):
    nota = _notes(hino, "Contralto", "3")[0]
    total = len(hino.note_ids())
    hino.to_rest(nota)
    assert hino.info(nota).is_rest
    nova = hino.insert_after(nota, rest=False)
    assert len(hino.note_ids()) == total + 1
    assert hino.info(nova).is_rest  # a cópia de uma pausa é uma pausa
    hino.set_pitch(nova, "F", 0, 4)
    assert hino.info(nova).describe().endswith("Fá4 (mínima)")
    hino.delete(nova)
    assert len(hino.note_ids()) == total


def test_backup_acompanha_e_as_outras_vozes_nao_andam(duas_vozes):
    e5, f5, c4, g4 = duas_vozes.note_ids()
    duas_vozes.set_duration(e5, "eighth")
    assert "<backup><duration>3</duration>" in duas_vozes.musicxml.read_text().replace("\n", "").replace(" ", "")
    nova = duas_vozes.insert_after(e5, rest=True)
    assert duas_vozes.info(nova).is_rest
    assert duas_vozes.measure_fill(e5) == (Fraction(2), Fraction(2))
    duas_vozes.delete(f5)
    assert duas_vozes.measure_fill(e5) == (Fraction(1), Fraction(2))
    # A voz de baixo continua começando no 1º tempo.
    baixo = [e for e in summarize_file(duas_vozes.musicxml).parts[0].events if "C4" in e.pitches]
    assert baixo[0].offset == 0.0


def test_acorde_muda_junto_e_perde_so_a_nota_apagada(duas_vozes):
    _e5, _f5, c4, g4 = duas_vozes.note_ids()
    assert duas_vozes.info(g4).in_chord
    duas_vozes.set_duration(g4, "quarter")
    assert duas_vozes.info(c4).type == "quarter"
    duas_vozes.delete(c4)
    assert not duas_vozes.info(g4).in_chord
    assert duas_vozes.info(g4).type == "quarter"


def test_figura_que_nao_cabe_nas_divisoes_reescala_a_parte(duas_vozes):
    e5 = duas_vozes.note_ids()[0]
    duas_vozes.set_duration(e5, "32nd")
    assert duas_vozes.measure_fill(e5)[0] == Fraction(1, 8) + 1
    eventos = summarize_file(duas_vozes.musicxml).parts[0].events
    assert [e.duration for e in eventos if e.pitches == ("E5",)] == [0.125]
    assert [e.offset for e in eventos if e.pitches == ("F5",)] == [0.125]


def test_nomes_das_partes_e_ids(tmp_path, duas_vozes):
    duas_vozes.rename_parts(["Órgão"])
    assert summarize_file(duas_vozes.musicxml).parts[0].name == "Órgão"
    copia = tmp_path / "copia.musicxml"
    shutil.copy(duas_vozes.musicxml, copia)
    ensure_note_ids(copia)  # já tem ids: não muda nada
    assert copia.read_bytes() == duas_vozes.musicxml.read_bytes()


def test_erros_claros(duas_vozes):
    with pytest.raises(EditError):
        duas_vozes.set_pitch("n99", "C", 0, 4)
    with pytest.raises(EditError):
        duas_vozes.set_pitch(duas_vozes.note_ids()[0], "H", 0, 4)


def test_alteracao_da_armadura():
    assert key_alter(-5, "B") == -1 and key_alter(-5, "G") == -1 and key_alter(-5, "C") == 0
    assert key_alter(2, "F") == 1 and key_alter(2, "C") == 1 and key_alter(2, "G") == 0
