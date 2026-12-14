from partituralab.analysis import load_score, merge_pages, summarize, summarize_file


def test_melodia_simples(exemplos):
    s = summarize_file(exemplos["01_melodia_simples"])
    assert s.instrument_count == 1
    assert [(k.measure, k.fifths) for k in s.key_changes] == [(1, 0)]
    assert [t.signature for t in s.time_changes] == ["4/4"]
    assert [t.bpm for t in s.tempo_changes] == [96.0]
    assert not s.has_modulation
    first = s.parts[0].events[:3]
    assert [(e.pitches, e.duration) for e in first] == [(("C4",), 1.0), (("D4",), 1.0), (("E4",), 1.0)]


def test_piano_conta_como_um_instrumento_com_duas_pautas(exemplos):
    s = summarize_file(exemplos["02_piano_sol_maior"])
    assert s.instrument_count == 1
    piano = s.parts[0]
    assert piano.staves == 2
    assert piano.measures == 8
    assert {e.staff for e in piano.events} == {1, 2}
    acordes = [e for e in piano.events if len(e.pitches) > 1]
    assert acordes[0].pitches == ("B2", "D3")


def test_modulacao_detectada_pela_mudanca_de_armadura(exemplos):
    s = summarize_file(exemplos["03_modulacao"])
    assert [(k.measure, k.fifths) for k in s.key_changes] == [(1, 2), (5, -2)]
    assert s.has_modulation
    ligadas = [e.tie for e in s.parts[0].events if e.tie]
    assert ligadas == ["start", "stop"]


def test_trio_tem_tres_instrumentos(exemplos):
    s = summarize_file(exemplos["04_trio"])
    assert s.instrument_count == 3
    assert [t.signature for t in s.time_changes] == ["6/8"]
    assert [(k.fifths) for k in s.key_changes] == [-1]


def test_juntar_paginas_renumera_compassos_e_mantem_pautas(exemplos):
    page = load_score(exemplos["02_piano_sol_maior"])
    merged = merge_pages([page, load_score(exemplos["02_piano_sol_maior"])])
    s = summarize(merged, estimate_key=False)
    assert s.instrument_count == 1
    assert s.parts[0].staves == 2
    assert s.parts[0].measures == 16


def test_resumo_em_json(exemplos, tmp_path):
    import json

    out = tmp_path / "resumo.json"
    summarize_file(exemplos["03_modulacao"]).save_json(out)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["has_modulation"] is True
    assert data["instrument_count"] == 1
