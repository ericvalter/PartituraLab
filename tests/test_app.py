import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from partituralab.analysis import summarize_file  # noqa: E402
from partituralab.render import describe_key_signature, render_pages  # noqa: E402


def test_descricao_da_armadura():
    assert describe_key_signature(0) == "sem acidentes (Dó maior / Lá menor)"
    assert describe_key_signature(2) == "2 sustenidos (Ré maior / Si menor)"
    assert describe_key_signature(-1) == "1 bemol (Fá maior / Ré menor)"


def test_desenha_partitura_reconhecida(exemplos):
    pages = render_pages(exemplos["04_trio"], width=800)
    assert len(pages) == 1
    assert pages[0][:8] == b"\x89PNG\r\n\x1a\n"


def test_resumo_em_html_mostra_modulacao(exemplos):
    from partituralab.app.main_window import summary_html

    html = summary_html(summarize_file(exemplos["03_modulacao"]))
    assert "Ré maior" in html and "Si♭ maior" in html
    assert "Modulação" in html


def test_janela_abre_imagem(exemplos, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from partituralab.app import main_window

    app = QApplication.instance() or QApplication([])
    window = main_window.MainWindow()
    started = []
    monkeypatch.setattr(window, "_start_recognition", started.append)

    png = tmp_path / "pagina.png"
    png.write_bytes(render_pages(exemplos["01_melodia_simples"], width=600)[0])
    window.open_file(png)

    assert started == [png]
    assert len(window.original_view.scene().items()) == 1
    assert not window.save_action.isEnabled()
    window.close()
    app.processEvents()


def test_desenho_aceita_caminho_com_espacos_e_acentos(exemplos, tmp_path):
    destino = tmp_path / "pasta com espaço e ação" / "partitura.musicxml"
    destino.parent.mkdir()
    destino.write_bytes(exemplos["01_melodia_simples"].read_bytes())
    assert len(render_pages(destino, width=600)) == 1


def test_dialogo_de_nomes_devolve_os_campos(monkeypatch):
    from PySide6.QtWidgets import QApplication, QDialog

    from partituralab.app import main_window

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.Accepted)
    assert main_window.ask_part_names(None, ["Voz 1", "Voz 2"]) == ["Voz 1", "Voz 2"]
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.Rejected)
    assert main_window.ask_part_names(None, ["Voz 1"]) is None


def test_clique_na_nota_corrige_e_desfaz(tmp_path):
    """Fluxo do app: clicar no Si do c. 18 (baixo), corrigir para Si𝄫, desfazer."""
    from pathlib import Path

    from PySide6.QtWidgets import QApplication

    from partituralab.analysis import load_score
    from partituralab.app import main_window
    from partituralab.editing import ensure_note_ids
    from partituralab.pipeline import Recognition, postprocess
    from partituralab.render import render_layout

    app = QApplication.instance() or QApplication([])
    score, _ = postprocess(load_score(Path(__file__).parent / "dados" / "bem-junto-a-cristo.homr.musicxml"))
    xml = tmp_path / "hino.musicxml"
    score.write("musicxml", fp=str(xml))
    ensure_note_ids(xml)
    resumo = tmp_path / "hino.resumo.json"
    rec = Recognition(xml, resumo, summarize_file(xml))
    window = main_window.MainWindow()
    pages = render_layout(xml)
    window._on_finished(rec, pages)

    editor = window.editor
    alvo = [i for i in editor.note_ids() if editor.info(i).part_name == "Baixo" and editor.info(i).measure == "18"][2]
    page = next(n for n, p in enumerate(pages) if alvo in p.notes)
    x, y = pages[page].notes[alvo]
    window._on_score_clicked(page, x + 10, y - 8)  # clique perto da cabeça da nota
    assert window.selected == alvo
    assert "Si2" in window.note_panel.title.text()

    window.note_panel.alter.setCurrentIndex(0)  # dobrado bemol
    window.note_panel.apply_button.click()
    assert "Si𝄫2" in window.note_panel.title.text()
    assert "B--2" in resumo.read_text(encoding="utf-8")
    assert window.undo_action.isEnabled()

    window.undo_action.trigger()
    assert "Si2" in window.note_panel.title.text()
    window._select_neighbor(1)
    assert window.selected != alvo
    window.close()
    app.processEvents()


def test_desenha_em_outra_thread(exemplos):
    """O app desenha na thread de reconhecimento e depois na da janela.

    O Verovio carrega as fontes por thread; sem ``setResourcePath`` explícito
    o desenho falhava na thread que não importou o módulo.
    """
    import threading

    resultados = []
    thread = threading.Thread(target=lambda: resultados.append(len(render_pages(exemplos["04_trio"], width=400))))
    thread.start()
    thread.join()
    assert resultados == [1]
    assert len(render_pages(exemplos["04_trio"], width=400)) == 1


def test_correcao_que_nao_desenha_e_desfeita_sozinha(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from partituralab.app import main_window
    from partituralab.pipeline import Recognition
    from partituralab.render import render_layout

    app = QApplication.instance() or QApplication([])
    xml = tmp_path / "duas.musicxml"
    xml.write_text(
        '<?xml version="1.0" encoding="UTF-8"?><score-partwise version="4.0"><part-list>'
        '<score-part id="P1"><part-name>Flauta</part-name></score-part></part-list><part id="P1">'
        '<measure number="1"><attributes><divisions>1</divisions><time><beats>1</beats>'
        "<beat-type>4</beat-type></time></attributes><note><pitch><step>C</step><octave>5</octave>"
        "</pitch><duration>1</duration><type>quarter</type></note></measure></part></score-partwise>",
        encoding="utf-8",
    )
    window = main_window.MainWindow()
    window._on_finished(Recognition(xml, tmp_path / "r.json", summarize_file(xml)), [])
    window._on_finished(Recognition(xml, tmp_path / "r.json", summarize_file(xml)), render_layout(xml))
    window._select(window.editor.note_ids()[0])
    antes = xml.read_bytes()

    erros = []
    monkeypatch.setattr(window, "_show_error", erros.append)
    monkeypatch.setattr(main_window, "render_layout", lambda _xml: (_ for _ in ()).throw(ValueError("falhou")))
    window._apply_change(("D", 0, 5), None)

    assert xml.read_bytes() == antes
    assert "desfeita" in erros[0]
    assert not window.editor.can_redo()
    assert "Dó5" in window.note_panel.title.text()
    window.close()
    app.processEvents()


def test_fluxo_real_do_app_reconhece_em_thread_e_corrige_na_janela(tmp_path, monkeypatch):
    """Como no PC: o worker (QThread) lê e desenha; depois a janela aplica uma correção."""
    import shutil
    from pathlib import Path

    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication

    from partituralab.analysis import load_score
    from partituralab.app import main_window, worker
    from partituralab.editing import ensure_note_ids
    from partituralab.pipeline import Recognition, postprocess

    app = QApplication.instance() or QApplication([])
    score, _ = postprocess(load_score(Path(__file__).parent / "dados" / "bem-junto-a-cristo.homr.musicxml"))
    pronto = tmp_path / "pronto.musicxml"
    score.write("musicxml", fp=str(pronto))

    def recognize(source, outdir, engine, progress=None, percent=None):
        outdir.mkdir(parents=True, exist_ok=True)
        xml = outdir / "hino.homr.musicxml"
        shutil.copy(pronto, xml)
        ensure_note_ids(xml)
        return Recognition(xml, outdir / "hino.resumo.json", summarize_file(xml))

    monkeypatch.setattr(worker, "recognize", recognize)
    window = main_window.MainWindow()
    erros = []
    monkeypatch.setattr(window, "_show_error", erros.append)
    png = tmp_path / "pagina.png"
    png.write_bytes(render_pages(pronto, width=400)[0])

    loop = QEventLoop()
    window.open_file(png)
    window._worker.finished.connect(lambda *_: QTimer.singleShot(0, loop.quit))
    window._worker.failed.connect(lambda *_: QTimer.singleShot(0, loop.quit))
    QTimer.singleShot(60000, loop.quit)
    loop.exec()

    assert window.editor is not None and window.layout_pages, erros
    assert window.progress.value() == 100
    nota = window.editor.note_ids()[0]
    window._select(nota)
    window._apply_change(("C", 1, 5), None)
    assert erros == []
    assert window.editor.info(nota).alter == 1
    window.close()
    app.processEvents()


def test_tocar_destaca_as_notas_e_comeca_na_selecionada(tmp_path, monkeypatch):
    """Sem saída de áudio de verdade: o tocador é trocado por um falso."""
    import shutil
    from pathlib import Path

    from PySide6.QtWidgets import QApplication, QGraphicsRectItem

    from partituralab.app import main_window
    from partituralab.editing import ensure_note_ids
    from partituralab.pipeline import Recognition
    from partituralab.render import render_layout

    app = QApplication.instance() or QApplication([])
    xml = tmp_path / "hino.musicxml"
    shutil.copy(Path(__file__).parent / "dados" / "bem-junto-a-cristo.gabarito.musicxml", xml)
    ensure_note_ids(xml)
    window = main_window.MainWindow()
    window._on_finished(Recognition(xml, tmp_path / "hino.json", summarize_file(xml)), render_layout(xml))
    assert window.play_action.isEnabled()

    chamadas = []
    monkeypatch.setattr(window.player, "load", lambda timeline, inst: chamadas.append(("load", inst)))
    monkeypatch.setattr(window.player, "play", lambda start: chamadas.append(("play", start)))
    monkeypatch.setattr(type(window.player), "loaded", property(lambda self: False))
    window._select("n2")  # 2ª nota do soprano: começa depois da mínima inicial (♩ = 92)
    window.mix_panel.set_all_instruments("Órgão")
    window.toggle_play()
    assert chamadas[0][0] == "load" and chamadas[0][1][0].instrument == "Órgão"
    assert chamadas[1][0] == "play" and abs(chamadas[1][1] - 120 / 92) < 1e-6

    def destaques():
        return [i for i in window.recognized_view.scene().items() if isinstance(i, QGraphicsRectItem)]

    window._on_play_position(0.1)
    assert window._playing_ids == ["n1", "n49", "n97", "n147"]  # o acorde das 4 vozes
    assert len(destaques()) == 4
    window.stop_playback()
    assert destaques() == []
    assert window.play_action.text() == "▶ Tocar"
    window.close()
    app.processEvents()


def test_sem_saida_de_audio_avisa(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from partituralab.app import player

    QApplication.instance() or QApplication([])

    class SemDispositivo:
        def isNull(self):
            return True

    monkeypatch.setattr("PySide6.QtMultimedia.QMediaDevices.defaultAudioOutput", lambda: SemDispositivo())
    with pytest.raises(player.PlaybackError, match="saída de áudio"):
        player._output_format()


def test_painel_de_vozes_silencia_e_destaca():
    from PySide6.QtWidgets import QApplication

    from partituralab.app.mix_panel import MixPanel

    QApplication.instance() or QApplication([])
    panel = MixPanel()
    avisos = []
    panel.changed.connect(lambda: avisos.append(1))
    panel.set_parts(["Soprano", "Contralto", "Tenor", "Baixo"])
    assert [v.volume for v in panel.mix().values()] == [1, 1, 1, 1]

    panel._rows[1][0].setChecked(False)  # silencia o contralto
    assert panel.enabled_parts() == {0, 2, 3}
    panel._rows[2][3].click()  # destaca o tenor
    assert panel.highlighted() == 2
    mix = panel.mix()
    assert mix[2].volume == 1 and mix[0].volume == 0.15 and not mix[1].enabled
    panel._rows[2][3].click()  # clicar de novo tira o destaque
    assert panel.highlighted() == -1 and panel.mix()[0].volume == 1
    panel._rows[3][1].setCurrentText("Cordas")
    assert panel.mix()[3].instrument == "Cordas"
    assert avisos

    panel.set_parts(["S", "C", "T", "B"])  # mesmo número de partes: mantém as regulagens
    assert panel.enabled_parts() == {0, 2, 3} and panel._rows[0][0].text() == "S"


def test_fonte_de_audio_troca_o_som_sem_perder_a_posicao():
    from PySide6.QtWidgets import QApplication

    from partituralab.app.player import _PcmSource

    QApplication.instance() or QApplication([])
    source = _PcmSource(b"abcdefgh", 2)
    assert bytes(source.read(3)) == b"cde"
    source.replace(b"ABCDEFGH")  # mudou o destaque/volume: segue do mesmo byte
    assert bytes(source.read(10)) == b"FGH"
    assert source.atEnd()
