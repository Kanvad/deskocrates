"""Monochrome vector icons and the Deskocrates app icon, drawn via QPainter."""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)

from ui.theme import resolve_quote_font


def _star_polygon(center: QPointF, outer_r: float, inner_r: float) -> QPolygonF:
    points: list[QPointF] = []
    for i in range(10):
        angle = math.radians(-90 + i * 36)
        r = outer_r if i % 2 == 0 else inner_r
        points.append(
            QPointF(
                center.x() + math.cos(angle) * r,
                center.y() + math.sin(angle) * r,
            )
        )
    return QPolygonF(points)


def render_icon(name: str, color: QColor, size: int = 16) -> QIcon:
    """Draw crisp monochrome vector icons via QPainter (AppImage-safe, HiDPI-ready)."""
    icon = QIcon()
    for scale in (1, 2):
        px = size * scale
        pixmap = QPixmap(px, px)
        pixmap.fill(Qt.GlobalColor.transparent)
        pixmap.setDevicePixelRatio(float(scale))

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        pen = QPen(color)
        pen.setWidthF(1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        s = float(size)
        cx = s / 2.0
        cy = s / 2.0

        if name == "settings":
            # Minimal gear: inner ring + 8 rounded teeth
            outer_path = QPainterPath()
            teeth = 8
            r_outer = s * 0.42
            r_inner = s * 0.30
            for i in range(teeth * 2):
                a1 = math.radians(i * (360.0 / (teeth * 2)) - 90)
                r = r_outer if i % 2 == 0 else r_inner
                pt = QPointF(cx + math.cos(a1) * r, cy + math.sin(a1) * r)
                if i == 0:
                    outer_path.moveTo(pt)
                else:
                    outer_path.lineTo(pt)
            outer_path.closeSubpath()
            painter.drawPath(outer_path)
            painter.drawEllipse(QPointF(cx, cy), s * 0.14, s * 0.14)

        elif name in {"star", "star_filled"}:
            poly = _star_polygon(QPointF(cx, cy + 0.3), s * 0.40, s * 0.19)
            if name == "star_filled":
                painter.setBrush(color)
            painter.drawPolygon(poly)

        elif name == "copy":
            back = QRectF(s * 0.30, s * 0.16, s * 0.48, s * 0.54)
            front = QRectF(s * 0.20, s * 0.30, s * 0.48, s * 0.54)
            painter.drawRoundedRect(back, 2.0, 2.0)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(Qt.GlobalColor.transparent)
            painter.drawRoundedRect(front.adjusted(-0.8, -0.8, 0.8, 0.8), 2.2, 2.2)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(front, 2.0, 2.0)

        elif name == "check":
            path = QPainterPath()
            path.moveTo(s * 0.20, s * 0.52)
            path.lineTo(s * 0.42, s * 0.74)
            path.lineTo(s * 0.80, s * 0.28)
            painter.drawPath(path)

        elif name == "pause":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(s * 0.27, s * 0.22, s * 0.16, s * 0.56), 1.5, 1.5)
            painter.drawRoundedRect(QRectF(s * 0.57, s * 0.22, s * 0.16, s * 0.56), 1.5, 1.5)

        elif name == "play":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            poly = QPolygonF(
                [
                    QPointF(s * 0.30, s * 0.20),
                    QPointF(s * 0.78, s * 0.50),
                    QPointF(s * 0.30, s * 0.80),
                ]
            )
            painter.drawPolygon(poly)

        elif name == "clear":
            painter.drawLine(QPointF(s * 0.28, s * 0.28), QPointF(s * 0.72, s * 0.72))
            painter.drawLine(QPointF(s * 0.72, s * 0.28), QPointF(s * 0.28, s * 0.72))

        elif name == "search":
            painter.drawEllipse(QPointF(s * 0.43, s * 0.43), s * 0.24, s * 0.24)
            painter.drawLine(QPointF(s * 0.61, s * 0.61), QPointF(s * 0.80, s * 0.80))

        painter.end()
        icon.addPixmap(pixmap)
    return icon


def build_app_icon(active: bool = True, busy: bool = False) -> QIcon:
    """Paint a crisp Deskocrates 'D' badge supporting active, paused, and refilling states."""
    icon = QIcon()
    bg_color = QColor("#2d5a7b") if active else QColor("#666b70")

    for size in (32, 64, 128, 256):
        img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)

        scale = size / 64.0
        painter = QPainter(img)
        # Keep the outer badge silhouette strictly 0/255 alpha (no fractional edge pixels)
        # to avoid bright corner halos when Wayland/Plasma mixes un-premultiplied window icons.
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.scale(scale, scale)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg_color)
        painter.drawRoundedRect(QRectF(4, 4, 56, 56), 13, 13)

        # Now draw crisp anti-aliased glyph & badges strictly inside the opaque silhouette
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        fg = QColor(255, 255, 255, 255 if active else 185)
        painter.setPen(fg)
        font = resolve_quote_font(34.0)
        font.setPixelSize(36)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(QRectF(0, -1, 64, 64), Qt.AlignmentFlag.AlignCenter, "D")

        if not active:
            slash_pen = QPen(QColor("#2b2e33"), 6.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(slash_pen)
            painter.drawLine(QPointF(16, 48), QPointF(48, 16))
            slash_fg = QPen(QColor("#e6e9ec"), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(slash_fg)
            painter.drawLine(QPointF(16, 48), QPointF(48, 16))
        elif busy:
            # Draw refill indicator dot strictly inside the opaque badge (no outer fringe)
            painter.setPen(QPen(QColor("#1e2329"), 2.0))
            painter.setBrush(QColor("#E0B35A"))
            painter.drawEllipse(QPointF(48, 48), 7.5, 7.5)

        painter.end()
        icon.addPixmap(QPixmap.fromImage(img))
    return icon
