"""Visualizador de páginas com rolagem e zoom (Ctrl + roda do mouse)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsScene, QGraphicsView

PAGE_GAP = 24


class PageView(QGraphicsView):
    """Mostra várias páginas empilhadas verticalmente."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(Qt.lightGray)
        self.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        self._fit_width = True

    def set_pages(self, pixmaps: list[QPixmap]) -> None:
        scene = self.scene()
        scene.clear()
        y = 0.0
        for pixmap in pixmaps:
            item = QGraphicsPixmapItem(pixmap)
            item.setTransformationMode(Qt.SmoothTransformation)
            item.setPos(0, y)
            scene.addItem(item)
            y += pixmap.height() + PAGE_GAP
        scene.setSceneRect(scene.itemsBoundingRect())
        self._fit_width = True
        self.fit_width()

    def clear(self) -> None:
        self.scene().clear()

    def fit_width(self) -> None:
        rect = self.scene().itemsBoundingRect()
        if rect.isEmpty():
            return
        self.resetTransform()
        scale = (self.viewport().width() - 4) / rect.width()
        self.scale(scale, scale)
        self.verticalScrollBar().setValue(self.verticalScrollBar().minimum())

    def zoom(self, factor: float) -> None:
        self._fit_width = False
        self.scale(factor, factor)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.zoom(1.15 if event.angleDelta().y() > 0 else 1 / 1.15)
        else:
            super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit_width:
            self.fit_width()
