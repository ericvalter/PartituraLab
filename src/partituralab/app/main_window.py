"""Janela principal: abrir partitura, reconhecer e conferir lado a lado."""

from __future__ import annotations

import html
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

from PySide6.QtCore import Qt, QThread
from PySide6.QtGui import QAction, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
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
from partituralab.editing import EditError, ScoreEditor
from partituralab.pipeline import Recognition
from partituralab.playback import Timeline, build_timeline
from partituralab.render import RenderedPage, describe_key_signature, render_layout
from partituralab import export
from partituralab.export import FORMATS as EXPORT_FORMATS

from .note_editor import NoteEditorPanel
from .mix_panel import MixPanel
from .page_view import PageView
from .player import PlaybackError, ScorePlayer
from .worker import RecognitionWorker

FILE_FILTER = "Partituras (*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp);;Todos os arquivos (*)"
PREVIEW_DPI = 150
#: Distância máxima (pixels da imagem desenhada) entre o clique e a nota.
CLICK_RADIUS = 45
#: Velocidades oferecidas para tocar (fração do andamento escrito).
EXPORT_FILTER = "MP3 (*.mp3);;MIDI (*.mid);;WAV (*.wav)"
EXPORT_SUFFIX_BY_FILTER = {"MP3 (*.mp3)": ".mp3", "MIDI (*.mid)": ".mid", "WAV (*.wav)": ".wav"}
SPEEDS = {"50%": 0.5, "75%": 0.75, "100%": 1.0, "125%": 1.25, "150%": 1.5}


class MainWindow(QMainWindow):
    def __init__(self, engine: str = "homr"):
        super().__init__()
        self.engine = engine
        self.source: Path | None = None
        self.result = None
        self.editor: ScoreEditor | None = None
        self.layout_pages: list[RenderedPage] = []
        self.selected: str | None = None
        self._thread: QThread | None = None
        self._worker: RecognitionWorker | None = None
        self._workdir = Path(tempfile.mkdtemp(prefix="partituralab_"))
        self.player = ScorePlayer(self)
        self.player.position.connect(self._on_play_position)
        self.player.finished.connect(self._on_play_finished)
        self.timeline: Timeline | None = None
        self._note_places: dict[str, tuple[int, float, float]] = {}  # id -> (página, x, y)
        self._playing_ids: list[str] = []

        self.setWindowTitle("PartituraLab")
        self.resize(1400, 900)
        self._build_toolbar()
        self._build_body()
        self._set_idle("Abra um PDF ou uma imagem de partitura para começar.")
        self._update_actions()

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

        self.undo_action = QAction("Desfazer", self, shortcut=QKeySequence.Undo)
        self.undo_action.triggered.connect(lambda: self._history("undo"))
        bar.addAction(self.undo_action)
        self.redo_action = QAction("Refazer", self, shortcut=QKeySequence("Ctrl+Y"))
        self.redo_action.triggered.connect(lambda: self._history("redo"))
        bar.addAction(self.redo_action)

        bar.addSeparator()
        for text, slot in (
            ("Ajustar à largura", lambda: self._for_views(PageView.fit_width)),
            ("Aproximar", lambda: self._for_views(lambda v: v.zoom(1.25))),
            ("Afastar", lambda: self._for_views(lambda v: v.zoom(0.8))),
        ):
            action = QAction(text, self)
            action.triggered.connect(slot)
            bar.addAction(action)

        bar.addSeparator()
        self.play_action = QAction("▶ Tocar", self, shortcut=QKeySequence(Qt.Key_Space))
        self.play_action.setToolTip("Tocar / pausar (Espaço). Com uma nota selecionada, começa nela.")
        self.play_action.triggered.connect(self.toggle_play)
        bar.addAction(self.play_action)
        self.stop_action = QAction("■ Parar", self)
        self.stop_action.triggered.connect(self.stop_playback)
        bar.addAction(self.stop_action)
        self.speed_box = QComboBox()
        self.speed_box.addItems(list(SPEEDS))
        self.speed_box.setCurrentText("100%")
        self.speed_box.setToolTip("Velocidade em relação ao andamento escrito")
        self.speed_box.currentTextChanged.connect(self._on_speed_changed)
        bar.addWidget(self.speed_box)
        self.export_action = QAction("Salvar som...", self)
        self.export_action.setToolTip("Salva o que está sendo tocado em MP3, MIDI ou WAV (com as regulagens das vozes)")
        self.export_action.triggered.connect(self.export_sound)
        bar.addAction(self.export_action)

    def _build_body(self) -> None:
        self.original_view = PageView()
        self.recognized_view = PageView()
        self.summary = QTextBrowser()
        self.note_panel = NoteEditorPanel()
        self.note_panel.apply_requested.connect(self._apply_change)
        self.note_panel.action_requested.connect(self._note_action)
        self.recognized_view.clicked.connect(self._on_score_clicked)
        for key, slot in (
            (Qt.Key_Left, lambda: self._select_neighbor(-1)),
            (Qt.Key_Right, lambda: self._select_neighbor(1)),
            (Qt.Key_Up, lambda: self._move_step(1)),
            (Qt.Key_Down, lambda: self._move_step(-1)),
            (Qt.Key_Delete, lambda: self._note_action("delete")),
        ):
            QShortcut(QKeySequence(key), self.recognized_view, slot)

        side = QSplitter(Qt.Vertical)
        self.mix_panel = MixPanel()
        self.mix_panel.changed.connect(self._on_sound_settings_changed)
        side.addWidget(self._titled("Vozes", self.mix_panel))
        side.addWidget(self._titled("Correção", self.note_panel))
        side.addWidget(self._titled("Resumo", self.summary))
        side.setSizes([220, 340, 340])
        side.setMinimumWidth(300)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._titled("Original", self.original_view))
        splitter.addWidget(self._titled(f"Leitura do motor ({self.engine})", self.recognized_view))
        splitter.addWidget(side)
        splitter.setSizes([540, 540, 320])
        self.setCentralWidget(splitter)

        self.status_label = QLabel()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setFormat("%p%")
        self.progress.setTextVisible(True)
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
        self._invalidate_audio()
        self.source = path
        self.result = None
        self.editor = None
        self.layout_pages = []
        self._select(None)
        self._update_actions()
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
        self.progress.setValue(0)
        self._set_busy("Iniciando reconhecimento...")
        outdir = self._workdir / "resultado" / path.stem
        self._thread = QThread(self)
        self._worker = RecognitionWorker(path, outdir, self.engine)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._set_busy)
        self._worker.percent.connect(self.progress.setValue)
        self._worker.finished.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)
        self._thread.start()

    def _on_finished(self, result, pages: list[RenderedPage]) -> None:
        try:
            self.editor = ScoreEditor(result.musicxml, result.summary_json, result.summary.warnings)
        except Exception as exc:  # sem editor o resto ainda funciona
            self.editor = None
            self._show_error(f"A correção manual não está disponível:\n{exc}")
        self._show_result(result, pages)
        self._update_actions()
        if pages:
            self._set_idle("Leitura concluída. Clique numa nota da leitura para corrigi-la.")
        else:
            self._set_idle(
                "Leitura concluída, mas não foi possível desenhar a partitura. "
                "O resumo e o MusicXML estão disponíveis."
            )

    def _show_result(self, result, pages: list[RenderedPage], keep_view: bool = False) -> None:
        self._invalidate_audio()  # a partitura mudou: o áudio é refeito no próximo "Tocar"
        self.result = result
        self.layout_pages = pages
        self._note_places = {
            note_id: (number, x, y) for number, page in enumerate(pages) for note_id, (x, y) in page.notes.items()
        }
        pixmaps = []
        for page in pages:
            pixmap = QPixmap()
            pixmap.loadFromData(page.png, "PNG")
            pixmaps.append(pixmap)
        self.recognized_view.set_pages(pixmaps, keep_view=keep_view)
        self.summary.setHtml(summary_html(result.summary))
        self.mix_panel.set_parts([part.name for part in result.summary.parts])

    def _update_actions(self) -> None:
        ready = self.result is not None
        self.save_action.setEnabled(ready)
        self.play_action.setEnabled(ready)
        self.stop_action.setEnabled(ready)
        self.export_action.setEnabled(ready)
        self.rename_action.setEnabled(ready and self.editor is not None)
        self.undo_action.setEnabled(self.editor is not None and self.editor.can_undo())
        self.redo_action.setEnabled(self.editor is not None and self.editor.can_redo())

    # ---- correção manual -------------------------------------------------------

    def _on_score_clicked(self, page: int, x: float, y: float) -> None:
        if self.editor is None or page >= len(self.layout_pages):
            return
        best, best_distance = None, CLICK_RADIUS**2
        for note_id, (nx, ny) in self.layout_pages[page].notes.items():
            distance = (nx - x) ** 2 + (ny - y) ** 2
            if distance < best_distance:
                best, best_distance = note_id, distance
        self._select(best)
        self.recognized_view.setFocus()

    def _select(self, note_id: str | None, scroll: bool = False) -> None:
        if self.editor is None or note_id not in self.editor.note_ids():
            note_id = None
        self.selected = note_id
        if note_id is None:
            self.recognized_view.mark(None)
            self.note_panel.show_note(None)
            return
        info = self.editor.info(note_id)
        self.note_panel.show_note(info, self._fill_text(note_id))
        for number, page in enumerate(self.layout_pages):
            if note_id in page.notes:
                self.recognized_view.mark(number, *page.notes[note_id], scroll=scroll)
                return
        self.recognized_view.mark(None)

    def _fill_text(self, note_id: str) -> str:
        filled, expected = self.editor.measure_fill(note_id)
        if expected is None or filled == expected:
            return ""
        word = "faltam" if filled < expected else "sobram"
        return f"<span style='color:#b00'>Este compasso: {word} {abs(expected - filled)} tempo(s) de semínima nesta voz.</span>"

    def _select_neighbor(self, step: int) -> None:
        if self.editor is not None and self.selected is not None:
            neighbor = self.editor.neighbor(self.selected, step)
            if neighbor is not None:
                self._select(neighbor, scroll=True)

    def _move_step(self, direction: int) -> None:
        """Sobe/desce um grau, com a alteração da armadura (↑/↓)."""
        if self.editor is None or self.selected is None:
            return
        info = self.editor.info(self.selected)
        if info.is_rest:
            return
        steps = "CDEFGAB"
        index = steps.index(info.step) + direction
        octave = info.octave + index // 7
        step = steps[index % 7]
        self._apply_change((step, self.editor.key_alter_at(self.selected, step), octave), None)

    def _apply_change(self, pitch, duration) -> None:
        if self.selected is not None:
            self._edit(lambda e: e.change(self.selected, pitch=pitch, duration=duration), self.selected)

    def _note_action(self, action: str) -> None:
        if self.editor is None or self.selected is None:
            return
        note_id = self.selected
        if action == "rest":
            self._edit(lambda e: e.to_rest(note_id), note_id)
        elif action == "delete":
            neighbor = self.editor.neighbor(note_id, 1) or self.editor.neighbor(note_id, -1)
            self._edit(lambda e: e.delete(note_id), neighbor)
        elif action in ("insert_note", "insert_rest"):
            self._edit(lambda e: e.insert_after(note_id, rest=action == "insert_rest"))

    def _history(self, which: str) -> None:
        if self.editor is not None:
            self._edit(lambda e: getattr(e, which)(), self.selected, transactional=False)

    def _edit(self, change, select: str | None = None, transactional: bool = True) -> None:
        """Aplica uma edição, refaz resumo e desenho e reseleciona a nota.

        A edição é uma transação: se o resumo ou o desenho falharem, ela é
        desfeita sozinha e o arquivo volta ao último estado que deu certo.
        """
        try:
            new_id = change(self.editor)
        except EditError as exc:
            self._show_error(str(exc))
            return
        try:
            summary = self.editor.summary()
            pages = render_layout(self.editor.musicxml)
        except Exception as exc:
            traceback.print_exc()
            if transactional:
                self.editor.rollback()
                self._refresh_after_rollback()
                self._show_error(f"A correção foi desfeita porque a partitura não pôde ser atualizada:\n{exc}")
            else:
                self._show_error(f"Não foi possível atualizar a partitura:\n{exc}")
            self._update_actions()
            return
        self._show_result(Recognition(self.result.musicxml, self.result.summary_json, summary), pages, keep_view=True)
        self._update_actions()
        self._select(new_id if isinstance(new_id, str) else select)
        self.statusBar().showMessage("Correção aplicada (Ctrl+Z desfaz).", 4000)

    def _refresh_after_rollback(self) -> None:
        try:  # o resumo JSON volta a corresponder ao MusicXML restaurado
            self.editor.summary()
        except Exception:
            traceback.print_exc()
        self._select(self.selected)

    def rename_voices(self) -> None:
        if self.result is None or self.editor is None:
            return
        names = ask_part_names(self, [p.name for p in self.result.summary.parts])
        if names is not None:
            self._edit(lambda e: e.rename_parts(names), self.selected)

    # ---- reprodução --------------------------------------------------------------

    def toggle_play(self) -> None:
        """Tocar, pausar ou continuar; começa na nota selecionada, se houver."""
        if self.result is None:
            return
        if self.player.is_playing():
            self.player.pause()
            self.play_action.setText("▶ Continuar")
            return
        if self.player.is_paused():
            self.player.resume()
            self.play_action.setText("⏸ Pausar")
            return
        try:
            start = 0.0
            if self.selected is not None:
                start = self._current_timeline().start_of(self.selected) or 0.0
            self._play_from(start)
        except (PlaybackError, OSError, ValueError) as exc:
            traceback.print_exc()
            self._show_error(f"Não foi possível tocar:\n{exc}")
            return
        self.play_action.setText("⏸ Pausar")
        self.status_label.setText("Tocando... (Espaço pausa)")

    def _current_timeline(self) -> Timeline:
        if self.timeline is None:
            self.timeline = build_timeline(self.result.musicxml, SPEEDS[self.speed_box.currentText()])
        return self.timeline

    def _play_from(self, start: float) -> None:
        if not self.player.loaded:
            self.status_label.setText("Preparando o som...")
            QApplication.processEvents()
            self.player.load(self._current_timeline(), self.mix_panel.mix())
        self.player.play(start)
        self.status_label.setText("Tocando... (Espaço pausa)")

    def _on_sound_settings_changed(self, *_args) -> None:
        """Vozes mudaram: remistura sem parar o som (só a soma é refeita)."""
        if self.result is None or self.player.set_mix(self.mix_panel.mix()):
            return
        self.timeline = None  # nada carregado ainda: o próximo Tocar sintetiza

    def _on_speed_changed(self, *_args) -> None:
        """A velocidade muda a linha do tempo: sintetiza de novo e continua do mesmo ponto."""
        if self.result is None:
            return
        playing, paused = self.player.is_playing(), self.player.is_paused()
        position = self.player.current_time()
        old_duration = self.timeline.duration if self.timeline else 0.0
        self.player.unload()
        self.timeline = None
        if not (playing or paused):
            return
        try:
            timeline = self._current_timeline()
            if old_duration:
                position *= timeline.duration / old_duration
            self._play_from(position)
            if paused:
                self.player.pause()
        except (PlaybackError, OSError, ValueError) as exc:
            self._on_play_finished()
            self._show_error(f"Não foi possível tocar:\n{exc}")

    def export_sound(self) -> None:
        if self.result is None or self.source is None:
            return
        suggestion = str(self.source.with_suffix(".mp3"))
        path, chosen = QFileDialog.getSaveFileName(self, "Salvar som", suggestion, EXPORT_FILTER)
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() not in EXPORT_FORMATS:  # sem extensão: usa a do filtro escolhido
            target = target.with_suffix(EXPORT_SUFFIX_BY_FILTER.get(chosen, ".mp3"))
        try:
            self.status_label.setText("Salvando o som...")
            QApplication.processEvents()
            export.save(target, self._current_timeline(), self.mix_panel.mix())
        except Exception as exc:
            traceback.print_exc()
            self._show_error(f"Não foi possível salvar o som:\n{exc}")
            return
        self.status_label.setText(f"Som salvo em {target}")

    def stop_playback(self) -> None:
        self.player.stop()
        self._on_play_finished()

    def _on_play_position(self, seconds: float) -> None:
        if self.timeline is None:
            return
        parts = self.mix_panel.enabled_parts()
        ids = self.timeline.active(seconds, parts)
        if ids == self._playing_ids:
            return
        self._playing_ids = ids
        self.recognized_view.highlight([self._note_places[i] for i in ids if i in self._note_places])

    def _on_play_finished(self) -> None:
        self._playing_ids = []
        self.recognized_view.highlight([], follow=False)
        self.play_action.setText("▶ Tocar")
        if self.result is not None:
            self.status_label.setText("Pronto para tocar de novo (Espaço).")

    def _invalidate_audio(self, *_args) -> None:
        if self.player.is_playing() or self.player.is_paused():
            self._on_play_finished()
        self.player.unload()
        self.timeline = None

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
        self.player.stop()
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
