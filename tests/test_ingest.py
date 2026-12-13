import pytest
from PIL import Image

from partituralab.ingest import load_pages


def test_imagem_vira_png_cinza(tmp_path):
    src = tmp_path / "foto.jpg"
    Image.new("RGB", (100, 50), "white").save(src)
    pages = load_pages(src, tmp_path / "out")
    assert len(pages) == 1
    with Image.open(pages[0]) as img:
        assert img.mode == "L"
        assert img.size == (100, 50)


def test_pdf_gera_uma_imagem_por_pagina(tmp_path):
    import pymupdf

    pdf = tmp_path / "doc.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.new_page()
        doc.save(pdf)
    pages = load_pages(pdf, tmp_path / "out", dpi=72)
    assert [p.name for p in pages] == ["doc_p001.png", "doc_p002.png"]


def test_formato_nao_suportado(tmp_path):
    with pytest.raises(ValueError):
        load_pages(tmp_path / "x.docx", tmp_path)
