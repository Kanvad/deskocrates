"""Custom PyQt6 widgets and delegates for Deskocrates."""

from __future__ import annotations

import math

from PyQt6.QtCore import QModelIndex, QPointF, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPen,
    QPolygonF,
    QTextDocument,
    QTextLayout,
    QTextOption,
)
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from core.models import QuoteResult
from ui.theme import (
    SLOT_SHORT_LABELS,
    derive_tokens,
    resolve_ui_font,
    slot_accent,
)


def _mini_star_polygon(center: QPointF, outer_r: float, inner_r: float) -> QPolygonF:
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


def _wrap_two_lines(text: str, font: QFont, max_width: float) -> list[str]:
    """Wrap text into at most two display lines, eliding the second line cleanly."""
    clean = " ".join(text.split())
    if not clean or max_width <= 20:
        return [clean] if clean else [""]

    layout = QTextLayout(clean, font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)

    lines: list[str] = []
    layout.beginLayout()
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(max_width)
        start = line.textStart()
        length = line.textLength()
        if len(lines) == 1 and start + length < len(clean):
            fm = QFontMetrics(font)
            lines.append(fm.elidedText(clean[start:], Qt.TextElideMode.ElideRight, int(max_width)))
            break
        lines.append(clean[start : start + length].strip())
        if len(lines) >= 2:
            break
    layout.endLayout()
    return lines or [clean]


class QuoteHistoryDelegate(QStyledItemDelegate):
    """Two-tier card-style item delegate for quote history lists."""

    _PAD_X = 12
    _PAD_Y = 9
    _META_HEIGHT = 16
    _GAP = 4

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        quote = index.data(Qt.ItemDataRole.UserRole)
        body_font = resolve_ui_font(9.5)
        fm = QFontMetrics(body_font)
        line_h = fm.lineSpacing()

        if not isinstance(quote, QuoteResult):
            return QSize(option.rect.width(), self._PAD_Y * 2 + self._META_HEIGHT + self._GAP + line_h)

        avail_w = max(120, option.rect.width() - self._PAD_X * 2)
        lines = _wrap_two_lines(quote.text, body_font, float(avail_w))
        content_h = self._META_HEIGHT + self._GAP + line_h * max(1, len(lines))
        return QSize(option.rect.width(), self._PAD_Y * 2 + content_h)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        quote = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(quote, QuoteResult):
            super().paint(painter, option, index)
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        palette = option.palette
        tokens = derive_tokens(palette, quote.time_slot)
        accent = slot_accent(quote.time_slot, palette)
        rect = QRectF(option.rect)

        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        # Row background
        bg_rect = rect.adjusted(3, 2, -3, -2)
        if is_selected:
            painter.setPen(QPen(accent, 1.0))
            painter.setBrush(tokens.accent_soft)
            painter.drawRoundedRect(bg_rect, 6.0, 6.0)
        elif is_hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tokens.surface_alt)
            painter.drawRoundedRect(bg_rect, 6.0, 6.0)

        # Subtle bottom divider (skip when selected)
        if not is_selected:
            div_pen = QPen(tokens.divider, 1.0)
            painter.setPen(div_pen)
            painter.drawLine(
                QPointF(rect.left() + self._PAD_X, rect.bottom() - 0.5),
                QPointF(rect.right() - self._PAD_X, rect.bottom() - 0.5),
            )

        # --- Metadata row ---
        left_x = rect.left() + self._PAD_X
        right_x = rect.right() - self._PAD_X
        meta_y = rect.top() + self._PAD_Y
        meta_font = resolve_ui_font(8.5, QFont.Weight.Medium)
        meta_fm = QFontMetrics(meta_font)
        painter.setFont(meta_font)

        time_part = quote.created_at[11:16] if len(quote.created_at) >= 16 else quote.created_at
        cursor_x = left_x

        if time_part:
            painter.setPen(tokens.muted_text)
            painter.drawText(
                QRectF(cursor_x, meta_y, 44.0, self._META_HEIGHT),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                time_part,
            )
            cursor_x += meta_fm.horizontalAdvance(time_part) + 7.0

        # Tiny slot color dot
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        dot_y = meta_y + (self._META_HEIGHT - 6.0) / 2.0
        painter.drawEllipse(QRectF(cursor_x, dot_y, 6.0, 6.0))
        cursor_x += 10.0

        slot_label = SLOT_SHORT_LABELS.get(quote.time_slot, quote.time_slot)
        painter.setPen(tokens.muted_text)
        slot_w = meta_fm.horizontalAdvance(slot_label) + 4.0
        painter.drawText(
            QRectF(cursor_x, meta_y, slot_w, self._META_HEIGHT),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            slot_label,
        )
        cursor_x += slot_w + 5.0

        # Compact AI badge for llama_cpp quotes
        if quote.source == "llama_cpp":
            badge_font = resolve_ui_font(7.5, QFont.Weight.DemiBold)
            badge_fm = QFontMetrics(badge_font)
            badge_text = "AI"
            badge_w = badge_fm.horizontalAdvance(badge_text) + 10.0
            badge_h = 13.0
            badge_rect = QRectF(cursor_x, meta_y + (self._META_HEIGHT - badge_h) / 2.0, badge_w, badge_h)
            painter.setPen(QPen(accent, 0.8))
            painter.setBrush(tokens.accent_soft)
            painter.drawRoundedRect(badge_rect, 4.0, 4.0)
            painter.setFont(badge_font)
            painter.setPen(accent)
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)

        # Favorite star on the right
        if quote.is_favorite:
            star_center = QPointF(right_x - 6.0, meta_y + self._META_HEIGHT / 2.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawPolygon(_mini_star_polygon(star_center, 5.5, 2.5))

        # --- Quote text (max 2 lines) ---
        body_font = resolve_ui_font(9.5)
        body_fm = QFontMetrics(body_font)
        line_h = body_fm.lineSpacing()
        body_y = meta_y + self._META_HEIGHT + self._GAP
        avail_w = max(80.0, right_x - left_x)
        lines = _wrap_two_lines(quote.text, body_font, avail_w)

        painter.setFont(body_font)
        painter.setPen(tokens.window_text)
        for i, line in enumerate(lines[:2]):
            painter.drawText(
                QRectF(left_x, body_y + i * line_h, avail_w, float(line_h)),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                line,
            )

        painter.restore()


class ElidedLabel(QLabel):
    """Single-line label that elides overflow text gracefully with an ellipsis."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._update_elided()

    def setText(self, text: str | None) -> None:  # noqa: N802
        self._full_text = text or ""
        self.setToolTip(self._full_text)
        self._update_elided()

    def fullText(self) -> str:
        return self._full_text

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_elided()

    def _update_elided(self) -> None:
        avail = max(0, self.width())
        if avail <= 4:
            super().setText(self._full_text)
            return
        fm = QFontMetrics(self.font())
        super().setText(fm.elidedText(self._full_text, Qt.TextElideMode.ElideRight, avail))


class QuoteLabel(QLabel):
    """Word-wrapping rich-text quote label with exact QTextDocument height calculation."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def _doc_height_for_width(self, width: int) -> int:
        doc = QTextDocument()
        doc.setDefaultFont(self.font())
        doc.setDocumentMargin(0.0)
        doc.setHtml(self.text())
        doc.setTextWidth(float(max(100, width)))
        return int(math.ceil(doc.size().height())) + 4

    def setText(self, text: str | None) -> None:  # noqa: N802
        super().setText(text or "")
        self.updateGeometry()

    def sync_height_for_width(self, width: int) -> int:
        needed = max(44, self._doc_height_for_width(width))
        if self.minimumHeight() != needed or self.maximumHeight() != needed:
            self.setFixedHeight(needed)
            self.updateGeometry()
        return needed

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return max(44, self._doc_height_for_width(width))

    def sizeHint(self) -> QSize:  # noqa: N802
        w = max(240, self.width() if self.width() > 60 else 380)
        return QSize(w, self.heightForWidth(w))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        w = max(200, self.width() if self.width() > 60 else 320)
        return QSize(180, self.heightForWidth(w))


class HeroQuoteCard(QFrame):
    """Rounded quote card with a crisp inset vertical accent bar (no QSS corner hook)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HeroQuoteCard")
        self._time_slot = "evening"

    def set_time_slot(self, time_slot: str) -> None:
        if self._time_slot != time_slot:
            self._time_slot = time_slot
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        accent = slot_accent(self._time_slot, self.palette())
        # Crisp rounded pill bar inset from the left card border — avoids tapered border-radius hooks
        bar_rect = QRectF(8.0, 14.0, 3.0, max(16.0, float(self.height()) - 28.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(bar_rect, 1.5, 1.5)
        painter.end()


class CleanComboBox(QComboBox):
    """ComboBox that replaces the clunky square drop-down box with a crisp vector chevron."""

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tokens = derive_tokens(self.palette())
        color = tokens.muted_text if self.isEnabled() else tokens.divider
        pen = QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = float(self.width()) - 13.0
        cy = float(self.height()) / 2.0 + 0.5
        painter.drawLine(QPointF(cx - 4.0, cy - 2.0), QPointF(cx, cy + 2.0))
        painter.drawLine(QPointF(cx, cy + 2.0), QPointF(cx + 4.0, cy - 2.0))
        painter.end()


class SmoothActivityBar(QWidget):
    """Slim 4px indeterminate bar with a smooth sliding accent pill (replaces Breeze dashes)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(6)
        self._phase = 0.0
        self._running = False
        self._timer = QTimer(self)
        self._timer.setInterval(24)
        self._timer.timeout.connect(self._advance)

    def set_running(self, running: bool) -> None:
        self._running = running
        if running:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self._phase = 0.0
        self.update()

    def _advance(self) -> None:
        self._phase = (self._phase + 0.028) % 1.0
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        if not self._running:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tokens = derive_tokens(self.palette())
        w = float(self.width())
        h = 4.0
        y = (float(self.height()) - h) / 2.0

        # Track
        painter.setPen(Qt.PenStyle.NoPen)
        track = QColor(tokens.window_text)
        track.setAlphaF(0.12 if tokens.is_dark else 0.10)
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(0.0, y, w, h), 2.0, 2.0)

        if self._running and w > 20.0:
            pill_w = max(44.0, w * 0.28)
            travel = w + pill_w
            x = self._phase * travel - pill_w
            left = max(0.0, x)
            right = min(w, x + pill_w)
            if right > left:
                painter.setBrush(tokens.accent)
                painter.drawRoundedRect(QRectF(left, y, right - left, h), 2.0, 2.0)
        painter.end()


class EmptyStateWidget(QFrame):
    """Minimal centered empty state shown when history/filter/search yields no items."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("EmptyStateFrame")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(5)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.title_label = QLabel("")
        self.title_label.setObjectName("EmptyStateTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setWordWrap(True)

        self.hint_label = QLabel("")
        self.hint_label.setObjectName("EmptyStateHint")
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint_label.setWordWrap(True)

        layout.addWidget(self.title_label)
        layout.addWidget(self.hint_label)

    def set_message(self, title: str, hint: str) -> None:
        self.title_label.setText(title)
        self.hint_label.setText(hint)


class SlotPoolBar(QWidget):
    """Compact horizontal gauge showing Rolling Pool fullness for one time slot."""

    def __init__(
        self,
        slot: str,
        label: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.slot = slot

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.setFixedHeight(20)

        self.dot = QLabel()
        self.dot.setFixedSize(8, 8)

        self.name_label = QLabel(label)
        self.name_label.setFixedWidth(48)

        self.bar = QProgressBar()
        self.bar.setObjectName("PoolBar")
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 5)
        self.bar.setValue(0)
        self.bar.setProperty("low", "true")

        self.count_label = QLabel("0/5")
        self.count_label.setFixedWidth(42)
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        row.addWidget(self.dot)
        row.addWidget(self.name_label)
        row.addWidget(self.bar, 1)
        row.addWidget(self.count_label)

        self.refresh_accent()

    def refresh_accent(self) -> None:
        accent = slot_accent(self.slot, self.palette())
        self.dot.setStyleSheet(
            f"background-color: {accent.name()}; border-radius: 4px;"
        )

    def set_values(self, count: int, target: int, low_watermark: int) -> None:
        safe_target = max(1, target)
        clamped = max(0, min(count, safe_target))
        self.bar.setRange(0, safe_target)
        self.bar.setValue(clamped)
        is_low = count < low_watermark
        low_str = "true" if is_low else "false"
        if self.bar.property("low") != low_str:
            self.bar.setProperty("low", low_str)
            style = self.bar.style()
            if style is not None:
                style.unpolish(self.bar)
                style.polish(self.bar)
        self.count_label.setText(f"{count}/{safe_target}")
        self.refresh_accent()
