"""Entrada: transforma PDF ou imagem em imagens de página prontas para o OMR."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
DEFAULT_DPI = 300


def load_pages(source: str | Path, workdir: str | Path, dpi: int = DEFAULT_DPI) -> list[Path]:
    """Gera uma imagem PNG em tons de cinza por página e devolve os caminhos.

    PDFs são rasterizados em ``dpi`` (300 é o recomendado pelos motores de OMR).
    Imagens são convertidas para PNG em tons de cinza, com a orientação EXIF
    corrigida (fotos de celular costumam vir giradas).
    """
    source = Path(source)
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    suffix = source.suffix.lower()

    if suffix == ".pdf":
        return _pdf_pages(source, workdir, dpi)
    if suffix in IMAGE_SUFFIXES:
        return [_normalize_image(source, workdir / f"{source.stem}_p001.png")]
    raise ValueError(f"Formato não suportado: {source.suffix} (use PDF ou imagem)")


def _pdf_pages(pdf: Path, workdir: Path, dpi: int) -> list[Path]:
    import pymupdf

    pages: list[Path] = []
    with pymupdf.open(pdf) as doc:
        for index, page in enumerate(doc, start=1):
            pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
            out = workdir / f"{pdf.stem}_p{index:03d}.png"
            pix.save(out)
            pages.append(out)
    return pages


def _normalize_image(image: Path, out: Path) -> Path:
    with Image.open(image) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "P"):
            background = Image.new("RGB", img.size, "white")
            background.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[-1])
            img = background
        img.convert("L").save(out)
    return out
