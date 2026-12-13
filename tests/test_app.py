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
