import wave
from pathlib import Path

import numpy as np
import pytest

from partituralab.cli import main as cli
from partituralab.editing import ensure_note_ids
from partituralab.playback import DEFAULT_BPM, build_timeline
from partituralab.synth import INSTRUMENTS, render

HINO = Path(__file__).parent / "dados" / "bem-junto-a-cristo.gabarito.musicxml"


def _xml(tmp_path, measures: str, tempo: str = "") -> Path:
    """Uma parte, 4/4, divisions=1; ``measures`` é o miolo de cada ``<measure>``."""
    body = "".join(
        f'<measure number="{n}">{"<attributes><divisions>1</divisions></attributes>" + tempo if n == 1 else ""}{m}</measure>'
        for n, m in enumerate(measures.split("|"), start=1)
    )
    path = tmp_path / "peca.musicxml"
    path.write_text(
        '<score-partwise><part-list><score-part id="P1"><part-name>Flauta</part-name></score-part></part-list>'
        f'<part id="P1">{body}</part></score-partwise>',
        encoding="utf-8",
    )
    return path


def _note(step: str, octave: int = 4, dur: int = 4, extra: str = "") -> str:
    return f"<note><pitch><step>{step}</step><octave>{octave}</octave></pitch><duration>{dur}</duration>{extra}</note>"


def test_andamento_e_duracoes_do_hino():
    timeline = build_timeline(HINO)
    assert timeline.part_names == ["Soprano", "Contralto", "Tenor", "Baixo"]
    assert len(timeline.sounds) == 196
    # ♩ = 92: a mínima inicial dura 2 * 60/92 s, e as 4 vozes começam juntas
    first = [s for s in timeline.sounds if s.start == 0]
    assert len(first) == 4
    assert first[0].end == pytest.approx(120 / 92)
    assert first[0].midi == 65  # Fá4 do soprano


def test_velocidade_muda_a_duracao():
    normal = build_timeline(HINO).duration
    assert build_timeline(HINO, speed=0.5).duration == pytest.approx(normal * 2)


def test_sem_andamento_usa_o_padrao(tmp_path):
    timeline = build_timeline(_xml(tmp_path, _note("C")))
    assert timeline.duration == pytest.approx(4 * 60 / DEFAULT_BPM)


def test_metronomo_em_minima(tmp_path):
    tempo = (
        "<direction><direction-type><metronome><beat-unit>half</beat-unit>"
        "<per-minute>60</per-minute></metronome></direction-type></direction>"
    )
    timeline = build_timeline(_xml(tmp_path, _note("C"), tempo))
    assert timeline.duration == pytest.approx(2.0)  # 𝅗𝅥 = 60 -> ♩ = 120


def test_ligadura_vira_um_som_e_acorde_soa_junto(tmp_path):
    tie_start = '<tie type="start"/>'
    tie_stop = '<tie type="stop"/>'
    path = _xml(
        tmp_path,
        _note("C", dur=2) + _note("E", dur=2) + "<note><chord/><pitch><step>G</step><octave>4</octave></pitch><duration>2</duration></note>"
        + "<note><pitch><step>E</step><octave>4</octave></pitch><duration>0</duration><grace/></note>"
        + "|" + _note("C", dur=2, extra=tie_start) + _note("C", dur=2, extra=tie_stop),
        '<sound tempo="60"/>',
    )
    ensure_note_ids(path)
    timeline = build_timeline(path)
    assert [(s.start, s.end, s.midi) for s in timeline.sounds] == [
        (0, 2, 60), (2, 4, 64), (2, 4, 67), (4, 8, 60),  # ligadura: um Dó de 4 s
    ]
    assert len(timeline.marks) == 5  # as duas notas ligadas são destacadas cada uma na sua vez
    assert timeline.active(2.5) == ["n2", "n3"]
    assert timeline.active(7) == ["n6"]
    assert timeline.start_of("n6") == 6


def test_ritornelo_com_casas(tmp_path):
    repeat_end = '<barline location="right"><ending number="1" type="stop"/><repeat direction="backward"/></barline>'
    ending_1 = '<barline location="left"><ending number="1" type="start"/></barline>'
    ending_2 = '<barline location="left"><ending number="2" type="start"/></barline>'
    forward = '<barline location="left"><repeat direction="forward"/></barline>'
    path = _xml(
        tmp_path,
        "|".join([
            _note("C"),
            forward + _note("D"),
            ending_1 + _note("E") + repeat_end,
            ending_2 + _note("F") + '<barline location="right"><ending number="2" type="discontinue"/></barline>',
            _note("G"),
        ]),
        '<sound tempo="60"/>',
    )
    notas = [s.midi for s in build_timeline(path).sounds]
    assert notas == [60, 62, 64, 62, 65, 67]  # Dó | Ré Mi :| Ré Fá | Sol


@pytest.mark.parametrize("name", list(INSTRUMENTS))
def test_sintetiza_na_altura_certa(tmp_path, name):
    timeline = build_timeline(_xml(tmp_path, _note("A"), '<sound tempo="120"/>'))  # Lá4, 2 s
    audio = render(timeline, name, rate=8000)
    assert 0.5 < np.max(np.abs(audio)) <= 1.0
    spectrum = np.abs(np.fft.rfft(audio[: 8000]))
    peaks = np.argsort(spectrum)[-3:]  # 1 s a 8000 Hz: cada posição = 1 Hz
    assert any(abs(peak - 440 * k) < 8 for peak in peaks for k in (1, 2))


def test_cli_gera_wav(tmp_path):
    destino = tmp_path / "hino.wav"
    assert cli(["tocar", str(HINO), "-o", str(destino), "--instrumento", "Órgão"]) == 0
    with wave.open(str(destino)) as f:
        assert f.getnframes() / f.getframerate() == pytest.approx(build_timeline(HINO).duration, abs=0.5)
