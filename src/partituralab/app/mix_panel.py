"""Painel "Vozes": quais partes tocar, com que instrumento e volume, e qual destacar."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from partituralab.synth import DEFAULT_INSTRUMENT, INSTRUMENTS, VoiceMix

DEFAULT_BACKGROUND = 15  # % do volume das outras vozes quando uma está em destaque
NO_HIGHLIGHT = -1


class MixPanel(QWidget):
    """Uma linha por parte: tocar (caixa), instrumento, volume e "destacar".

    Destacar uma voz deixa as outras com ``fundo`` % do volume delas, só como
    referência. ``changed`` avisa qualquer mudança (o app refaz o som).
    """

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[tuple[QCheckBox, QComboBox, QSlider, QRadioButton]] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        top = QHBoxLayout()
        top.addWidget(QLabel("Todas:"))
        self.all_instruments = QComboBox()
        self.all_instruments.addItems(list(INSTRUMENTS))
        self.all_instruments.setCurrentText(DEFAULT_INSTRUMENT)
        self.all_instruments.setToolTip("Troca o instrumento de todas as vozes")
        self.all_instruments.textActivated.connect(self.set_all_instruments)
        top.addWidget(self.all_instruments, 1)
        layout.addLayout(top)

        self.grid = QGridLayout()
        for column, title in enumerate(("Tocar", "Instrumento", "Volume", "Destacar")):
            self.grid.addWidget(QLabel(f"<small>{title}</small>"), 0, column)
        layout.addLayout(self.grid)
        self.highlight_group = QButtonGroup(self)
        self.highlight_group.setExclusive(False)  # para poder desmarcar clicando de novo
        self.highlight_group.idClicked.connect(self._on_highlight_clicked)

        bottom = QHBoxLayout()
        bottom.addWidget(QLabel("Outras vozes no destaque:"))
        self.background = QSlider(Qt.Horizontal)
        self.background.setRange(0, 100)
        self.background.setValue(DEFAULT_BACKGROUND)
        self.background.setToolTip("Volume das vozes que não estão em destaque")
        self.background_label = QLabel(f"{DEFAULT_BACKGROUND}%")
        self.background.valueChanged.connect(lambda v: self.background_label.setText(f"{v}%"))
        self.background.sliderReleased.connect(self._emit_if_highlighted)
        self.background.valueChanged.connect(lambda _v: self.background.isSliderDown() or self._emit_if_highlighted())
        bottom.addWidget(self.background, 1)
        bottom.addWidget(self.background_label)
        layout.addLayout(bottom)
        layout.addStretch(1)

    # ---- partes ---------------------------------------------------------------

    def set_parts(self, names: list[str]) -> None:
        """Monta uma linha por parte; com o mesmo número de partes, mantém as regulagens."""
        if len(names) == len(self._rows):
            for (check, *_), name in zip(self._rows, names):
                check.setText(name)
            return
        for row in self._rows:
            for widget in row:
                self.grid.removeWidget(widget)
                widget.deleteLater()
        self._rows = []
        for index, name in enumerate(names):
            check = QCheckBox(name)
            check.setChecked(True)
            check.toggled.connect(self.changed)
            combo = QComboBox()
            combo.addItems(list(INSTRUMENTS))
            combo.setCurrentText(self.all_instruments.currentText())
            combo.currentTextChanged.connect(self.changed)
            volume = QSlider(Qt.Horizontal)
            volume.setRange(0, 100)
            volume.setValue(100)
            volume.setMinimumWidth(70)
            volume.sliderReleased.connect(self.changed)
            volume.valueChanged.connect(lambda _v, s=volume: s.isSliderDown() or self.changed.emit())
            star = QRadioButton()
            star.setToolTip(f"Destacar {name}: as outras vozes ficam baixinhas")
            self.highlight_group.addButton(star, index)
            for column, widget in enumerate((check, combo, volume, star)):
                self.grid.addWidget(widget, index + 1, column)
            self._rows.append((check, combo, volume, star))

    # ---- regulagens --------------------------------------------------------------

    def highlighted(self) -> int:
        return next((i for i, row in enumerate(self._rows) if row[3].isChecked()), NO_HIGHLIGHT)

    def set_highlighted(self, part: int) -> None:
        for index, row in enumerate(self._rows):
            row[3].setChecked(index == part)
        self.changed.emit()

    def set_all_instruments(self, name: str) -> None:
        for _check, combo, _volume, _star in self._rows:
            combo.blockSignals(True)
            combo.setCurrentText(name)
            combo.blockSignals(False)
        self.changed.emit()

    def enabled_parts(self) -> set[int]:
        return {i for i, (check, *_rest) in enumerate(self._rows) if check.isChecked()}

    def mix(self) -> dict[int, VoiceMix]:
        star = self.highlighted()
        background = self.background.value() / 100
        result = {}
        for index, (check, combo, volume, _star) in enumerate(self._rows):
            level = volume.value() / 100
            if star != NO_HIGHLIGHT and index != star:
                level *= background
            result[index] = VoiceMix(combo.currentText(), level, check.isChecked())
        return result

    def _on_highlight_clicked(self, part: int) -> None:
        # comportamento de "um ou nenhum": clicar no marcado tira o destaque
        checked = self._rows[part][3].isChecked()
        self.set_highlighted(part if checked else NO_HIGHLIGHT)

    def _emit_if_highlighted(self) -> None:
        if self.highlighted() != NO_HIGHLIGHT:
            self.changed.emit()
