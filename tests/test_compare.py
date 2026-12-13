from dataclasses import replace

from partituralab.analysis import summarize_file
from partituralab.compare import _sequence_accuracy, compare
from partituralab.model import Event


def test_identico_tem_nota_maxima(exemplos):
    s = summarize_file(exemplos["02_piano_sol_maior"])
    f = compare(s, s)
    assert f.score == 100.0
    assert f.event_accuracy == 1.0


def test_nota_errada_reduz_precisao_de_altura_mas_nao_de_ritmo(exemplos):
    expected = summarize_file(exemplos["01_melodia_simples"])
    recognized = summarize_file(exemplos["01_melodia_simples"])
    events = recognized.parts[0].events
    events[0] = replace(events[0], pitches=("D4",))
    f = compare(expected, recognized)
    assert f.pitch_accuracy < 1.0
    assert f.rhythm_accuracy == 1.0


def test_pausas_consecutivas_sao_somadas(exemplos):
    expected = summarize_file(exemplos["03_modulacao"])
    recognized = summarize_file(exemplos["03_modulacao"])
    events = recognized.parts[0].events
    i = next(i for i, e in enumerate(events) if e.is_rest)
    half = replace(events[i], duration=events[i].duration / 2)
    events[i : i + 1] = [half, replace(half, offset=half.offset + half.duration)]
    assert compare(expected, recognized).event_accuracy == 1.0


def test_instrumentos_agrupados_errado_nao_afetam_as_notas(exemplos):
    expected = summarize_file(exemplos["04_trio"])
    recognized = summarize_file(exemplos["04_trio"])
    # simula um motor que juntou as três partes num instrumento de três pautas
    merged = recognized.parts[0]
    for staff, part in enumerate(recognized.parts, start=1):
        if staff > 1:
            merged.events.extend(replace(e, staff=staff) for e in part.events)
    recognized.parts = [merged]
    f = compare(expected, recognized)
    assert not f.instruments_ok
    assert f.event_accuracy == 1.0


def test_distancia_de_edicao():
    assert _sequence_accuracy([1, 2, 3, 4], [1, 2, 3, 4]) == 1.0
    assert _sequence_accuracy([1, 2, 3, 4], [1, 3, 4]) == 0.75
    assert _sequence_accuracy([], []) == 1.0
