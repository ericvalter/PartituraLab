"""Reconhecimento em segundo plano, para a janela não travar."""

from __future__ import annotations

import traceback
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from partituralab.pipeline import recognize
from partituralab.render import render_layout


#: Parte da barra (em %) que é do reconhecimento; o resto é o desenho da leitura.
RECOGNITION_SHARE = 92


class RecognitionWorker(QObject):
    progress = Signal(str)
    #: Quanto já foi feito, de 0 a 100.
    percent = Signal(int)
    #: (resultado do pipeline, páginas desenhadas da leitura com a posição de cada nota)
    finished = Signal(object, list)
    failed = Signal(str)

    def __init__(self, source: Path, outdir: Path, engine: str = "homr"):
        super().__init__()
        self.source = source
        self.outdir = outdir
        self.engine = engine

    def run(self) -> None:
        try:
            result = recognize(
                self.source,
                self.outdir,
                self.engine,
                progress=self.progress.emit,
                percent=lambda p: self.percent.emit(p * RECOGNITION_SHARE // 100),
            )
            self.progress.emit("Desenhando a partitura reconhecida...")
            try:
                pages = render_layout(result.musicxml)
            except Exception:  # a leitura deu certo; só o desenho falhou
                traceback.print_exc()
                pages = []
            self.percent.emit(100)
            self.finished.emit(result, pages)
        except Exception as exc:  # mostra qualquer erro na janela em vez de fechar o app
            traceback.print_exc()
            self.failed.emit(str(exc) or exc.__class__.__name__)
