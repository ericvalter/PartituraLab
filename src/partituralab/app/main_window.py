"""Janela principal: abrir partitura, reconhecer e conferir lado a lado."""

from __future__ import annotations

import html
import shutil
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QThread
from PySide6.QtGui import QAction, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QSplitter,
    QTextBrowser,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from partituralab.ingest import load_pages
from partituralab.model import ScoreSummary
from partituralab.pipeline import rename_parts
from partituralab.render import describe_key_signature, render_pages

from .page_view import PageView
from .worker import RecognitionWorker

FILE_FILTER = "Partituras (*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp);;Todos os arquivos (*)"
PREVIEW_DPI = 150


class MainWindow(QMainWindow):
    def __init__(self, engine: str = "homr"):
        super().__init__()
        self.engine = engine
        self.source: Path | None = None
        self.result = None
        self._thread: QThread | None = None
        self._worker: RecognitionWorker | None = None
        self._workdir = Path(tempfile.mkdtemp(prefix="partituralab_"))

        self.setWindowTitle("PartituraLab")
        self.resize(1400, 900)
        self._build_toolbar()
        self._build_body()
        self._set_idle("Abra um PDF ou uma imagem de partitura para começar.")

    # ---- montagem da janela -------------------------------------------------

    def _build_toolbar(self) -> None:
        bar = QToolBar("Principal", self)
        bar.setMovable(False)
        bar.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(bar)

        self.open_action = QAction("Abrir partitura...", self, shortcut=QKeySequence.Open)
        self.open_action.triggered.connect(self.choose_file)
        bar.addAction(self.open_action)

        self.save_action = QAction("Salvar MusicXML...", self, shortcut=QKeySequence.Save)
        self.save_action.triggered.connect(self.save_musicxml)
        self.save_action.setEnabled(False)
        bar.addAction(self.save_action)

        self.rename_action = QAction("Nomear vozes...", self)
        self.rename_action.triggered.connect(self.rename_voices)
        self.rename_action.setEnabled(False)
        bar.addAction(self.rename_action)

        bar.addSeparator()
        for text, slot in (
            ("Ajustar à largura", lambda: self._for_views(PageView.fit_width)),
            ("Aproximar", lambda: self._for_views(lambda v: v.zoom(1.25))),
            ("Afastar", lambda: self._for_views(lambda v: v.zoom(0.8))),
        ):
            action = QAction(text, self)
            action.triggered.connect(slot)
            bar.addAction(action)

    def _build_body(self) -> None:
        self.original_view = PageView()
        self.recognized_view = PageView()
        self.summary = QTextBrowser()
        self.summary.setMinimumWidth(260)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._titled("Original", self.original_view))
        splitter.addWidget(self._titled(f"Leitura do motor ({self.engine})", self.recognized_view))
        splitter.addWidget(self._titled("Resumo", self.summary))
        splitter.setSizes([560, 560, 280])
        self.setCentralWidget(splitter)

        self.status_label = QLabel()
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)  # indeterminado
        self.progress.setMaximumWidth(220)
        self.statusBar().addWidget(self.status_label, 1)
        self.statusBar().addPermanentWidget(self.progress)

    @staticmethod
    def _titled(title: str, widget: QWidget) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(4, 4, 4, 4)
        label = QLabel(f"<b>{title}</b>")
        layout.addWidget(label)
        layout.addWidget(widget, 1)
        return box

    def _for_views(self, fn) -> None:
        for view in (self.original_view, self.recognized_view):
            fn(view)

    # ---- fluxo ----------------------------------------------------------------

    def choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Abrir partitura", "", FILE_FILTER)
        if path:
            self.open_file(Path(path))

    def open_file(self, path: Path) -> None:
        if self._thread is not None:
            return
        self.source = path
        self.result = None
        self.save_action.setEnabled(False)
        self.rename_action.setEnabled(False)
        self.recognized_view.clear()
        self.summary.clear()
        self.setWindowTitle(f"PartituraLab — {path.name}")

        try:
            preview_dir = self._workdir / "previa" / path.stem
            shutil.rmtree(preview_dir, ignore_errors=True)
            pages = load_pages(path, preview_dir, dpi=PREVIEW_DPI)
            self.original_view.set_pages([QPixmap(str(p)) for p in pages])
        except Exception as exc:
            self._show_error(f"Não foi possível abrir o arquivo:\n{exc}")
            return

        self._start_recognition(path)

    def _start_recognition(self, path: Path) -> None:
        self._set_busy("Iniciando reconhecimento...")
        outdir = self._workdir / "resultado" / path.stem
        self._thread = QThread(self)
        self._worker = RecognitionWorker(path, outdir, self.engine)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._set_busy)
        self._worker.finished.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)
        self._thread.start()

    def _on_finished(self, result, pages: list[bytes]) -> None:
        pixmaps = self._show_result(result, pages)
        self.save_action.setEnabled(True)
        self.rename_action.setEnabled(True)
        if pixmaps:
            self._set_idle("Leitura concluída. Confira a partitura reconhecida com a original.")
        else:
            self._set_idle(
                "Leitura concluída, mas não foi possível desenhar a partitura. "
                "O resumo e o MusicXML estão disponíveis."
            )

    def _show_result(self, result, pages: list[bytes]) -> list[QPixmap]:
        self.result = result
        pixmaps = []
        for png in pages:
            pixmap = QPixmap()
            pixmap.loadFromData(png, "PNG")
            pixmaps.append(pixmap)
        self.recognized_view.set_pages(pixmaps)
        self.summary.setHtml(summary_html(result.summary))
        return pixmaps

    def rename_voices(self) -> None:
        if self.result is None:
            return
        names = ask_part_names(self, [p.name for p in self.result.summary.parts])
        if names is None:
            return
        try:
            result = rename_parts(self.result, names)
            pages = render_pages(result.musicxml)
        except Exception as exc:
            self._show_error(f"Não foi possível renomear as vozes:\n{exc}")
            return
        self._show_result(result, pages)
        self.statusBar().showMessage("Nomes das vozes atualizados.", 5000)

    def _on_failed(self, message: str) -> None:
        self._set_idle("O reconhecimento falhou.")
        self._show_error(f"O reconhecimento falhou:\n{message}")

    def _cleanup_thread(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
        if self._thread is not None:
            self._thread.deleteLater()
        self._worker = None
        self._thread = None

    def save_musicxml(self) -> None:
        if self.result is None or self.source is None:
            return
        suggestion = str(self.source.with_suffix(".musicxml"))
        path, _ = QFileDialog.getSaveFileName(self, "Salvar MusicXML", suggestion, "MusicXML (*.musicxml)")
        if path:
            shutil.copyfile(self.result.musicxml, path)
            shutil.copyfile(self.result.summary_json, Path(path).with_suffix(".resumo.json"))
            self.statusBar().showMessage(f"Salvo em {path}", 5000)

    # ---- estado -----------------------------------------------------------------

    def _set_busy(self, message: str) -> None:
        self.open_action.setEnabled(False)
        self.progress.show()
        self.status_label.setText(message)

    def _set_idle(self, message: str) -> None:
        self.open_action.setEnabled(True)
        self.progress.hide()
        self.status_label.setText(message)

    def _show_error(self, message: str) -> None:
        QMessageBox.warning(self, "PartituraLab", message)

    def closeEvent(self, event):
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(2000)
        shutil.rmtree(self._workdir, ignore_errors=True)
        super().closeEvent(event)


def ask_part_names(parent: QWidget, current: list[str]) -> list[str] | None:
    """Diálogo com um campo por parte. Devolve os nomes ou ``None`` se cancelado."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Nomear vozes")
    form = QFormLayout(dialog)
    fields = []
    for number, name in enumerate(current, start=1):
        field = QLineEdit(name)
        form.addRow(f"Parte {number} (de cima para baixo):", field)
        fields.append(field)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() != QDialog.Accepted:
        return None
    return [f.text() for f in fields]


def summary_html(summary: ScoreSummary) -> str:
    """Resumo em HTML para o painel lateral."""
    esc = html.escape
    rows = []
    if summary.warnings:
        rows.append("<h3>Conferir</h3><ul>")
        rows.extend(f"<li>{esc(w)}</li>" for w in summary.warnings)
        rows.append("</ul>")
    rows.append(f"<h3>{summary.instrument_count} instrumento(s)</h3><ul>")
    for part in summary.parts:
        notes = sum(1 for e in part.events if not e.is_rest)
        rows.append(
            f"<li><b>{esc(part.name)}</b>: {part.staves} pauta(s), "
            f"{part.measures} compassos, {notes} notas/acordes</li>"
        )
    rows.append("</ul><h3>Armadura</h3><ul>")
    for k in summary.key_changes:
        rows.append(f"<li>compasso {k.measure}: {esc(describe_key_signature(k.fifths))}</li>")
    rows.append("</ul>")
    if summary.has_modulation:
        rows.append("<p><b>Modulação:</b> a armadura muda ao longo da música.</p>")
    rows.append("<h3>Fórmula de compasso</h3><ul>")
    for t in summary.time_changes:
        rows.append(f"<li>compasso {t.measure}: {esc(t.signature)}</li>")
    rows.append("</ul>")
    if summary.tempo_changes:
        rows.append("<h3>Andamento</h3><ul>")
        for t in summary.tempo_changes:
            bpm = f"{t.bpm:g} bpm" if t.bpm else ""
            rows.append(f"<li>compasso {t.measure}: {esc(' '.join(x for x in (t.text or '', bpm) if x))}</li>")
        rows.append("</ul>")
    return "".join(rows)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication(argv)
    app.setApplicationName("PartituraLab")
    window = MainWindow()
    window.show()
    if len(argv) > 1:  # permite abrir direto: partituralab-app arquivo.pdf
        window.open_file(Path(argv[1]))
    return app.exec()
