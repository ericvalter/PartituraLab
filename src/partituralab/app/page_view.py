"""Visualizador de páginas com rolagem, zoom (Ctrl + roda do mouse) e clique."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
)

PAGE_GAP = 24
CLICK_TOLERANCE = 6  # pixels de tela que o mouse pode andar e ainda contar como clique
MARK_RADIUS = 28
PLAY_HALF_WIDTH, PLAY_HALF_HEIGHT = 22, 30  # destaque da nota tocando
PLAY_COLOR = QColor(20, 150, 60)


class PageView(QGraphicsView):
    """Mostra várias páginas empilhadas verticalmente.

    ``clicked`` informa (página, x, y) em pixels da imagem da página quando o
    usuário clica sem arrastar.
    """

    clicked = Signal(int, float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(Qt.lightGray)
        self.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        self._fit_width = True
        self._page_tops: list[float] = []
        self._mark: QGraphicsEllipseItem | None = None
        self._playing: list[QGraphicsRectItem] = []
        self._press = None

    def set_pages(self, pixmaps: list[QPixmap], keep_view: bool = False) -> None:
        scene = self.scene()
        scene.clear()
        self._mark = None
        self._playing = []
        self._page_tops = []
        y = 0.0
        for pixmap in pixmaps:
            self._page_tops.append(y)
            item = QGraphicsPixmapItem(pixmap)
            item.setTransformationMode(Qt.SmoothTransformation)
            # guarda a página já reduzida ao tamanho da tela: sem isso, cada quadro do destaque
            # durante o toque reescalava a imagem inteira (2000 px) com suavização
            item.setCacheMode(QGraphicsItem.DeviceCoordinateCache)
            item.setPos(0, y)
            scene.addItem(item)
            y += pixmap.height() + PAGE_GAP
        scene.setSceneRect(scene.itemsBoundingRect())
        if keep_view:  # depois de uma correção, não pular para o início
            return
        self._fit_width = True
        self.fit_width()

    def clear(self) -> None:
        self.scene().clear()
        self._mark = None
        self._playing = []
        self._page_tops = []

    def highlight(self, points: list[tuple[int, float, float]], follow: bool = True) -> None:
        """Destaca as notas que estão tocando; ``follow`` rola a tela para acompanhá-las."""
        for item in self._playing:
            self.scene().removeItem(item)
        self._playing = []
        w, h = PLAY_HALF_WIDTH, PLAY_HALF_HEIGHT
        for page, x, y in points:
            if page >= len(self._page_tops):
                continue
            item = self.scene().addRect(-w, -h, 2 * w, 2 * h, QPen(PLAY_COLOR, 3), QColor(20, 150, 60, 60))
            item.setPos(QPointF(x, self._page_tops[page] + y))
            item.setZValue(9)
            self._playing.append(item)
        if follow and self._playing:
            top = min(self._playing, key=lambda i: i.y())
            visible = self.mapToScene(self.viewport().rect()).boundingRect()
            if not visible.adjusted(0, 60, 0, -60).contains(top.pos()):
                # pula para deixar a linha que toca no terço de cima da tela
                x = visible.center().x() if visible.left() < top.x() < visible.right() else top.x()
                self.centerOn(QPointF(x, top.y() + visible.height() / 6))

    def mark(self, page: int | None, x: float = 0, y: float = 0, scroll: bool = False) -> None:
        """Destaca um ponto (a nota selecionada); ``page=None`` tira o destaque."""
        if self._mark is not None:
            self.scene().removeItem(self._mark)
            self._mark = None
        if page is None or page >= len(self._page_tops):
            return
        r = MARK_RADIUS
        self._mark = self.scene().addEllipse(-r, -r, 2 * r, 2 * r, QPen(QColor(220, 30, 30), 5), QColor(220, 30, 30, 50))
        self._mark.setPos(QPointF(x, self._page_tops[page] + y))
        self._mark.setZValue(10)
        if scroll:
            self.ensureVisible(self._mark, 80, 80)

    def mousePressEvent(self, event):
        self._press = event.position()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self._press is None or event.button() != Qt.LeftButton:
            return
        moved = (event.position() - self._press).manhattanLength()
        self._press = None
        if moved > CLICK_TOLERANCE:
            return
        point = self.mapToScene(event.position().toPoint())
        for page in reversed(range(len(self._page_tops))):
            if point.y() >= self._page_tops[page]:
                self.clicked.emit(page, point.x(), point.y() - self._page_tops[page])
                return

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
