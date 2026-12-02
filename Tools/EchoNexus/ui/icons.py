from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF


def _canvas(size: int = 16) -> tuple[QPixmap, QPainter]:
    pm = QPixmap(size * 2, size * 2)  # Rendu 2x pour netteté HiDPI
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pm, p


def icon_refresh(color: str = "#E5E7EB") -> QIcon:
    pm, p = _canvas(16)
    pen = QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawArc(QRectF(3.0, 3.0, 10.0, 10.0), 40 * 16, 285 * 16)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawPolygon(QPolygonF([QPointF(13.5, 2.5), QPointF(13.5, 7.0), QPointF(9.5, 5.5)]))
    p.end()
    return QIcon(pm)


def icon_play(color: str = "#FFFFFF") -> QIcon:
    pm, p = _canvas(16)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawPolygon(QPolygonF([QPointF(4.0, 2.8), QPointF(13.2, 8.0), QPointF(4.0, 13.2)]))
    p.end()
    return QIcon(pm)


def icon_pause(color: str = "#E5E7EB") -> QIcon:
    pm, p = _canvas(16)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(3.5, 3.0, 3.2, 10.0), 1.0, 1.0)
    p.drawRoundedRect(QRectF(9.3, 3.0, 3.2, 10.0), 1.0, 1.0)
    p.end()
    return QIcon(pm)


def icon_stop(color: str = "#FFFFFF") -> QIcon:
    pm, p = _canvas(16)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(3.5, 3.5, 9.0, 9.0), 1.8, 1.8)
    p.end()
    return QIcon(pm)


def icon_reset(color: str = "#E5E7EB") -> QIcon:
    pm, p = _canvas(16)
    pen = QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawArc(QRectF(3.0, 3.0, 10.0, 10.0), 140 * 16, -285 * 16)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawPolygon(QPolygonF([QPointF(2.5, 2.5), QPointF(2.5, 7.0), QPointF(6.5, 5.5)]))
    p.end()
    return QIcon(pm)


def icon_clear(color: str = "#E5E7EB") -> QIcon:
    pm, p = _canvas(16)
    pen = QPen(QColor(color), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(QPointF(6.2, 2.5), QPointF(9.8, 2.5))
    p.drawLine(QPointF(2.8, 4.2), QPointF(13.2, 4.2))
    p.drawRoundedRect(QRectF(4.2, 4.2, 7.6, 9.3), 1.2, 1.2)
    p.drawLine(QPointF(6.8, 6.8), QPointF(6.8, 11.0))
    p.drawLine(QPointF(9.2, 6.8), QPointF(9.2, 11.0))
    p.end()
    return QIcon(pm)


def icon_export(color: str = "#E5E7EB") -> QIcon:
    pm, p = _canvas(16)
    pen = QPen(QColor(color), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(QPointF(8.0, 2.5), QPointF(8.0, 9.8))
    p.drawLine(QPointF(5.2, 7.2), QPointF(8.0, 10.0))
    p.drawLine(QPointF(10.8, 7.2), QPointF(8.0, 10.0))
    p.drawLine(QPointF(2.8, 10.5), QPointF(2.8, 13.0))
    p.drawLine(QPointF(2.8, 13.0), QPointF(13.2, 13.0))
    p.drawLine(QPointF(13.2, 13.0), QPointF(13.2, 10.5))
    p.end()
    return QIcon(pm)