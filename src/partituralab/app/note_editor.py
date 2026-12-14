"""Painel de correção da nota selecionada na partitura reconhecida."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from partituralab.editing import ALTER_SIGNS, NOTE_TYPES, STEP_NAMES, STEPS, NoteInfo

ALTER_LABELS = {-2: "𝄫 dobrado bemol", -1: "♭ bemol", 0: "♮ natural", 1: "♯ sustenido", 2: "𝄪 dobrado sustenido"}
DOT_LABELS = ["sem ponto", "pontuada", "duplamente pontuada"]


class NoteEditorPanel(QWidget):
    """Mostra a nota clicada e pede as correções à janela (que fala com o ``ScoreEditor``)."""

    #: (step, alter, octave) ou None, (tipo, pontos) ou None
    apply_requested = Signal(object, object)
    #: "rest", "delete", "insert_note" ou "insert_rest"
    action_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._info: NoteInfo | None = None

        self.title = QLabel()
        self.title.setWordWrap(True)
        self.fill = QLabel()
        self.fill.setWordWrap(True)

        self.step = QComboBox()
        for step in STEPS:
            self.step.addItem(STEP_NAMES[step], step)
        self.alter = QComboBox()
        for alter in ALTER_SIGNS:
            self.alter.addItem(ALTER_LABELS[alter], alter)
        self.octave = QSpinBox()
        self.octave.setRange(0, 8)
        self.note_type = QComboBox()
        for name, (_quarters, label) in NOTE_TYPES.items():
            self.note_type.addItem(label, name)
        self.dots = QComboBox()
        self.dots.addItems(DOT_LABELS)
        # Numa pausa, só vira nota se o usuário mexer na altura.
        self._pitch_touched = False
        for signal in (self.step.activated, self.alter.activated, self.octave.valueChanged):
            signal.connect(self._touch_pitch)

        pitch_row = QHBoxLayout()
        pitch_row.addWidget(self.step)
        pitch_row.addWidget(self.alter, 1)
        pitch_row.addWidget(QLabel("oitava"))
        pitch_row.addWidget(self.octave)
        duration_row = QHBoxLayout()
        duration_row.addWidget(self.note_type, 1)
        duration_row.addWidget(self.dots, 1)

        form = QFormLayout()
        form.addRow("Altura:", pitch_row)
        form.addRow("Figura:", duration_row)

        self.apply_button = QPushButton("Aplicar")
        self.apply_button.setDefault(True)
        self.apply_button.clicked.connect(self._apply)
        buttons = QGridLayout()
        buttons.addWidget(self.apply_button, 0, 0, 1, 2)
        for index, (text, action) in enumerate(
            (
                ("Virar pausa", "rest"),
                ("Apagar", "delete"),
                ("Inserir nota depois", "insert_note"),
                ("Inserir pausa depois", "insert_rest"),
            )
        ):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, a=action: self.action_requested.emit(a))
            buttons.addWidget(button, 1 + index // 2, index % 2)
        self._buttons = [self.apply_button] + [
            buttons.itemAt(i).widget() for i in range(1, buttons.count())
        ]

        hint = QLabel(
            "<small>Clique numa nota da leitura. Teclado: ←/→ muda de nota, ↑/↓ sobe/desce um grau, "
            "Delete apaga, Ctrl+Z desfaz, Ctrl+Y refaz.</small>"
        )
        hint.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.title)
        layout.addWidget(self.fill)
        layout.addLayout(form)
        layout.addLayout(buttons)
        layout.addWidget(hint)
        layout.addStretch(1)
        self.show_note(None)

    def show_note(self, info: NoteInfo | None, fill_text: str = "") -> None:
        self._info = info
        for widget in (self.step, self.alter, self.octave, self.note_type, self.dots, *self._buttons):
            widget.setEnabled(info is not None)
        if info is None:
            self.title.setText("<i>Nenhuma nota selecionada.</i>")
            self.fill.clear()
            return
        self.title.setText(f"<b>{info.describe()}</b>")
        self.fill.setText(fill_text)
        if not info.is_rest:
            self.step.setCurrentIndex(STEPS.index(info.step))
            self.alter.setCurrentIndex(list(ALTER_SIGNS).index(info.alter))
            self.octave.setValue(info.octave)
        if info.type in NOTE_TYPES:
            self.note_type.setCurrentIndex(list(NOTE_TYPES).index(info.type))
        self.dots.setCurrentIndex(min(info.dots, 2))
        self._pitch_touched = False

    def _touch_pitch(self, *_args) -> None:
        self._pitch_touched = True

    def _apply(self) -> None:
        info = self._info
        if info is None:
            return
        pitch = (self.step.currentData(), self.alter.currentData(), self.octave.value())
        if pitch == (info.step, info.alter, info.octave) or (info.is_rest and not self._pitch_touched):
            pitch = None
        duration = (self.note_type.currentData(), self.dots.currentIndex())
        if duration == (info.type, info.dots):
            duration = None
        if pitch is not None or duration is not None:
            self.apply_requested.emit(pitch, duration)
