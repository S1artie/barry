# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent normalized-preview and exact-analyzed-frame surfaces."""
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QColor, QImage, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView


class ImageView(QGraphicsView):
    """UI-thread surface retaining its Frame while Qt displays its grayscale bytes.

    Scene coordinates are normalized image pixels (x right, y down). Native
    geometry belongs only on the accepted analyzed surface, never a newer preview.
    """
    def __init__(self, name, parent=None):
        """Create an initially empty named scene with fit-to-window behavior."""
        super().__init__(parent)
        self.setObjectName(name)
        self.setScene(QGraphicsScene(self))
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.frame = None
        self._overlays = []
        self._fit = True

    def set_frame(self, frame):
        """Replace image ownership and remove old geometry; None clears the surface."""
        changed = (self.frame is None or frame is None
                   or (self.frame.gray.width, self.frame.gray.height) != (frame.gray.width, frame.gray.height))
        self.frame = frame
        self.scene().clear()
        self._overlays.clear()
        if frame is None:
            return
        gray = frame.gray
        image = QImage(*gray.gray_args, QImage.Format.Format_Grayscale8)
        self.scene().addPixmap(QPixmap.fromImage(image))
        self.scene().setSceneRect(0, 0, gray.width, gray.height)
        if self._fit or changed:
            self.fit()

    def overlays(self, records=(), references=(), bounds=True, corners=True, show_references=True):
        """Replace geometry in image pixels with cosmetic, zoom-independent strokes.

        Bounds use exclusive right/bottom edges; corners are alternating x/y.
        References are visually separate incomplete annotations, not native results.
        """
        for item in self._overlays:
            self.scene().removeItem(item)
        self._overlays.clear()
        if self.frame is None:
            return
        for reference, rows in ((False, records), (True, references if show_references else ())):
            for index, row in enumerate(rows):
                region = row.region if reference else row
                color = QColor("#ffb300" if reference else "#00cc70")
                pen = QPen(color, 1.5, Qt.PenStyle.DashLine if reference else Qt.PenStyle.SolidLine)
                pen.setCosmetic(True)
                if bounds:
                    self._overlays.append(self.scene().addRect(region.left, region.top,
                        region.right - region.left, region.bottom - region.top, pen))
                if corners:
                    points = QPolygonF([QPointF(x, y) for x, y in zip(region.corners[::2], region.corners[1::2])])
                    self._overlays.append(self.scene().addPolygon(points, pen))
                label = self.scene().addSimpleText(f"{'Reference (incomplete)' if reference else 'Native'} {index + 1}")
                label.setBrush(color)
                label.setPos(region.left, region.top)
                label.setFlag(label.GraphicsItemFlag.ItemIgnoresTransformations)
                self._overlays.append(label)

    def fit(self):
        """Enable persistent aspect-preserving fit, including subsequent resizes."""
        self._fit = True
        if self.frame:
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def actual(self):
        """Disable automatic fit and restore one scene pixel per view unit."""
        self._fit = False
        self.resetTransform()

    def zoom(self, factor):
        """Apply relative zoom only while resulting scale remains within 0.01..64."""
        self._fit = False
        scale = self.transform().m11() * factor
        if 0.01 <= scale <= 64:
            self.scale(factor, factor)

    def wheelEvent(self, event):
        """Consume wheel input as anchored zoom rather than scrolling."""
        self.zoom(1.2 if event.angleDelta().y() > 0 else 1 / 1.2)
        event.accept()

    def resizeEvent(self, event):
        """Reapply fit after layout changes only if manual zoom has not disabled it."""
        super().resizeEvent(event)
        if self._fit:
            self.fit()
