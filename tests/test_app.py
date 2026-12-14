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


def test_desenha_em_outra_thread_depois_de_importar_em_uma(exemplos):
    """O app importa o Verovio na thread do reconhecimento e desenha na da janela."""
    import threading

    results = []
    worker = threading.Thread(target=lambda: results.append(len(render_pages(exemplos["01_melodia_simples"], 600))))
    worker.start()
    worker.join()
    assert results == [1]
    assert len(render_pages(exemplos["01_melodia_simples"], width=600)) == 1
