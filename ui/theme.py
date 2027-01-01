"""Palette-aware theme, typography resolution, and monochrome vector icons."""

from __future__ import annotations

import math
from dataclasses import dataclass

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
)

# Balanced dark/light accents for each of the four daily time slots.
SLOT_ACCENTS: dict[str, dict[str, str]] = {
    "morning": {"dark": "#E0B35A", "light": "#B87A14"},
    "noon": {"dark": "#5FC2A4", "light": "#228065"},
    "afternoon": {"dark": "#CC8B6B", "light": "#9E5637"},
    "evening": {"dark": "#8F9BE8", "light": "#4D5BB3"},
}

SLOT_SHORT_LABELS: dict[str, str] = {
    "morning": "Sáng",
    "noon": "Trưa",
    "afternoon": "Chiều",
    "evening": "Tối",
}

QUOTE_FONT_CANDIDATES: tuple[str, ...] = ("Lora", "Noto Serif", "DejaVu Serif")
UI_FONT_CANDIDATES: tuple[str, ...] = ("Inter", "Noto Sans")
MONO_FONT_CANDIDATES: tuple[str, ...] = (
    "Noto Sans Mono",
    "JetBrains Mono",
    "JetBrainsMono",
    "DejaVu Sans Mono",
)

_font_family_cache: dict[tuple[str, ...], str] = {}


@dataclass(frozen=True)
class ThemeTokens:
    """Derived colors computed dynamically from the active QPalette."""

    is_dark: bool
    window: QColor
    window_text: QColor
    base: QColor
    surface: QColor
    surface_alt: QColor
    border: QColor
    divider: QColor
    muted_text: QColor
    highlight: QColor
    highlight_text: QColor
    accent: QColor
    accent_soft: QColor
    ok: QColor
    warn: QColor
    error: QColor


def is_dark_palette(palette: QPalette) -> bool:
    """Return True when the active window background is dark."""
    return palette.color(QPalette.ColorRole.Window).lightnessF() < 0.5


def blend_colors(base: QColor, target: QColor, ratio: float) -> QColor:
    """Linearly interpolate between two colors (ratio in [0.0, 1.0])."""
    t = max(0.0, min(1.0, ratio))
    inv = 1.0 - t
    return QColor(
        round(base.red() * inv + target.red() * t),
        round(base.green() * inv + target.green() * t),
        round(base.blue() * inv + target.blue() * t),
        round(base.alpha() * inv + target.alpha() * t),
    )


def rgba(color: QColor, alpha: float) -> str:
    """Format a QColor as a CSS rgba() string."""
    a = max(0.0, min(1.0, alpha))
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {a:.3f})"


def slot_accent(time_slot: str, palette: QPalette) -> QColor:
    """Return the tuned accent color for time_slot matching the active light/dark mode."""
    mode = "dark" if is_dark_palette(palette) else "light"
    entry = SLOT_ACCENTS.get(time_slot, SLOT_ACCENTS["evening"])
    return QColor(entry[mode])


def derive_tokens(palette: QPalette, time_slot: str = "evening") -> ThemeTokens:
    """Derive cohesive UI color tokens from QPalette without hardcoding a single theme."""
    dark = is_dark_palette(palette)
    window = palette.color(QPalette.ColorRole.Window)
    window_text = palette.color(QPalette.ColorRole.WindowText)
    base = palette.color(QPalette.ColorRole.Base)
    highlight = palette.color(QPalette.ColorRole.Highlight)
    highlight_text = palette.color(QPalette.ColorRole.HighlightedText)
    accent = slot_accent(time_slot, palette)

    surface = blend_colors(window, base, 0.72 if dark else 0.90)
    surface_alt = blend_colors(window, window_text, 0.06 if dark else 0.045)
    border = blend_colors(window, window_text, 0.14 if dark else 0.12)
    divider = blend_colors(window, window_text, 0.10 if dark else 0.09)
    muted_text = blend_colors(window_text, window, 0.38 if dark else 0.36)
    accent_soft = blend_colors(surface, accent, 0.18 if dark else 0.12)

    ok = QColor("#5FC2A4" if dark else "#1F7A5D")
    warn = QColor("#E0B35A" if dark else "#B07210")
    error = QColor("#E07A7A" if dark else "#B53838")

    return ThemeTokens(
        is_dark=dark,
        window=window,
        window_text=window_text,
        base=base,
        surface=surface,
        surface_alt=surface_alt,
        border=border,
        divider=divider,
        muted_text=muted_text,
        highlight=highlight,
        highlight_text=highlight_text,
        accent=accent,
        accent_soft=accent_soft,
        ok=ok,
        warn=warn,
        error=error,
    )


def resolve_font_family(candidates: tuple[str, ...], fallback: str = "") -> str:
    """Return the first installed font family from candidates, or fallback."""
    if candidates in _font_family_cache:
        return _font_family_cache[candidates]

    installed = set(QFontDatabase.families())
    chosen = fallback
    for family in candidates:
        if family in installed:
            chosen = family
            break
    _font_family_cache[candidates] = chosen
    return chosen


def clear_font_cache() -> None:
    """Clear cached font family lookups (useful for testing)."""
    _font_family_cache.clear()


def resolve_quote_font(point_size: float = 14.0) -> QFont:
    """Resolve classic serif font for philosophy quotes."""
    family = resolve_font_family(QUOTE_FONT_CANDIDATES)
    font = QFont(family) if family else QFont()
    if not family:
        font.setStyleHint(QFont.StyleHint.Serif)
    font.setPointSizeF(point_size)
    font.setWeight(QFont.Weight.Normal)
    return font


def resolve_ui_font(
    point_size: float | None = None,
    weight: QFont.Weight = QFont.Weight.Normal,
) -> QFont:
    """Resolve clean sans-serif font for interface chrome."""
    family = resolve_font_family(UI_FONT_CANDIDATES)
    font = QFont(family) if family else QFont()
    if not family:
        font.setStyleHint(QFont.StyleHint.SansSerif)
    if point_size is not None:
        font.setPointSizeF(point_size)
    font.setWeight(weight)
    return font


def resolve_mono_font(
    point_size: float = 10.0,
    weight: QFont.Weight = QFont.Weight.Medium,
) -> QFont:
    """Resolve monospace font for steady countdown figures."""
    family = resolve_font_family(MONO_FONT_CANDIDATES)
    font = QFont(family) if family else QFont()
    if not family:
        font.setStyleHint(QFont.StyleHint.Monospace)
    font.setFixedPitch(True)
    font.setPointSizeF(point_size)
    font.setWeight(weight)
    return font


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


def build_stylesheet(palette: QPalette, time_slot: str = "evening") -> str:
    """Build a complete palette-aware QSS stylesheet tuned for Breeze Dark & Light."""
    t = derive_tokens(palette, time_slot)
    quote_hover = blend_colors(t.highlight, t.window_text, 0.12)
    quote_press = blend_colors(t.highlight, t.window, 0.12)
    btn_hover = blend_colors(t.surface_alt, t.window_text, 0.08)
    btn_press = blend_colors(t.surface_alt, t.window_text, 0.14)

    ui_family = resolve_font_family(UI_FONT_CANDIDATES)
    mono_family = resolve_font_family(MONO_FONT_CANDIDATES)
    ui_font_rule = f'font-family: "{ui_family}", sans-serif;' if ui_family else ""
    mono_font_rule = f'font-family: "{mono_family}", monospace;' if mono_family else ""

    return f"""
    QMainWindow, QDialog {{
        background-color: {t.window.name()};
        color: {t.window_text.name()};
        {ui_font_rule}
    }}

    QWidget#MainRoot {{
        background-color: {t.window.name()};
    }}

    QLabel {{
        color: {t.window_text.name()};
        background: transparent;
    }}

    QLabel#SlotBadge {{
        background-color: {t.accent_soft.name()};
        color: {t.accent.name()};
        border: 1px solid {rgba(t.accent, 0.35)};
        border-radius: 10px;
        padding: 2px 9px;
        font-size: 11px;
        font-weight: 600;
    }}

    QLabel#ContextSummary {{
        color: {t.muted_text.name()};
        font-size: 12px;
    }}

    QLabel#QuoteMeta {{
        color: {t.muted_text.name()};
        font-size: 11px;
    }}

    QLabel#CountdownLabel {{
        {mono_font_rule}
        color: {t.window_text.name()};
        font-size: 12px;
        font-weight: 600;
    }}

    QLabel#CountdownMuted {{
        color: {t.muted_text.name()};
        font-size: 12px;
        font-weight: 500;
    }}

    QLabel#SectionLabel {{
        color: {t.muted_text.name()};
        font-size: 11px;
        font-weight: 600;
    }}

    QLabel#FooterStatus {{
        color: {t.muted_text.name()};
        font-size: 11px;
    }}

    QLabel#MutedHint {{
        color: {t.muted_text.name()};
        font-size: 11px;
    }}

    QFrame#SectionDivider {{
        background-color: {t.divider.name()};
        max-height: 1px;
        min-height: 1px;
        border: none;
    }}

    QFrame#HeroQuoteCard {{
        background-color: {t.surface.name()};
        border: 1px solid {t.border.name()};
        border-radius: 8px;
    }}

    QProgressBar#CountdownProgress {{
        background-color: {rgba(t.window_text, 0.12 if t.is_dark else 0.10)};
        border: none;
        border-radius: 2px;
        min-height: 4px;
        max-height: 4px;
    }}

    QProgressBar#CountdownProgress::chunk {{
        background-color: {t.accent.name()};
        border-radius: 2px;
    }}

    QPushButton#PrimaryCTA {{
        background-color: {t.highlight.name()};
        color: {t.highlight_text.name()};
        border: none;
        border-radius: 7px;
        padding: 9px 16px;
        font-size: 13px;
        font-weight: 600;
    }}

    QPushButton#PrimaryCTA:hover {{
        background-color: {quote_hover.name()};
    }}

    QPushButton#PrimaryCTA:pressed {{
        background-color: {quote_press.name()};
    }}

    QPushButton#PrimaryCTA:focus {{
        border: 1px solid {rgba(t.highlight_text, 0.55)};
    }}

    QPushButton#IconBtn {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 3px;
        min-width: 26px;
        min-height: 24px;
    }}

    QPushButton#IconBtn:hover {{
        background-color: {t.surface_alt.name()};
        border-color: {t.border.name()};
    }}

    QPushButton#IconBtn:pressed {{
        background-color: {btn_press.name()};
    }}

    QPushButton#CardActionBtn {{
        background-color: transparent;
        color: {t.muted_text.name()};
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 3px 7px;
        font-size: 11px;
        min-height: 24px;
    }}

    QPushButton#CardActionBtn:hover {{
        background-color: {t.surface_alt.name()};
        color: {t.window_text.name()};
        border-color: {t.border.name()};
    }}

    QPushButton#CardActionBtn:pressed {{
        background-color: {btn_press.name()};
    }}

    QPushButton#CardActionBtn[active="true"] {{
        color: {t.accent.name()};
    }}

    QFrame#SegmentGroup {{
        background-color: {t.surface_alt.name()};
        border: 1px solid {t.border.name()};
        border-radius: 6px;
    }}

    QPushButton#SegmentBtn {{
        background-color: transparent;
        color: {t.muted_text.name()};
        border: none;
        border-radius: 4px;
        padding: 3px 8px;
        font-size: 11px;
        font-weight: 500;
        min-height: 22px;
    }}

    QPushButton#SegmentBtn:hover {{
        color: {t.window_text.name()};
        background-color: {btn_hover.name()};
    }}

    QPushButton#SegmentBtn:checked {{
        background-color: {t.surface.name()};
        color: {t.window_text.name()};
        border: 1px solid {t.border.name()};
        font-weight: 600;
    }}

    QPushButton#FilterPill {{
        background-color: transparent;
        color: {t.muted_text.name()};
        border: 1px solid transparent;
        border-radius: 10px;
        padding: 2px 9px;
        font-size: 11px;
        font-weight: 500;
        min-height: 22px;
    }}

    QPushButton#FilterPill:hover {{
        color: {t.window_text.name()};
        background-color: {t.surface_alt.name()};
    }}

    QPushButton#FilterPill:checked {{
        background-color: {t.accent_soft.name()};
        color: {t.accent.name()};
        border: 1px solid {rgba(t.accent, 0.35)};
        font-weight: 600;
    }}

    QComboBox#CompactCombo {{
        background-color: {t.surface_alt.name()};
        color: {t.window_text.name()};
        border: 1px solid {t.border.name()};
        border-radius: 6px;
        padding: 3px 26px 3px 10px;
        font-size: 11px;
        min-height: 22px;
    }}

    QComboBox#CompactCombo:hover {{
        border-color: {rgba(t.window_text, 0.28)};
    }}

    QComboBox#CompactCombo::drop-down {{
        border: none;
        background: transparent;
        width: 24px;
    }}

    QComboBox#CompactCombo::down-arrow {{
        image: none;
        width: 0px;
        height: 0px;
    }}

    QLineEdit#SearchInput {{
        background-color: {t.surface.name()};
        color: {t.window_text.name()};
        border: 1px solid {t.border.name()};
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 12px;
        min-height: 22px;
    }}

    QLineEdit#SearchInput:focus {{
        border-color: {t.accent.name()};
    }}

    QListWidget#HistoryList {{
        background-color: {t.surface.name()};
        border: 1px solid {t.border.name()};
        border-radius: 8px;
        padding: 2px;
        outline: none;
    }}

    QListWidget#HistoryList::item {{
        border: none;
        padding: 0px;
        margin: 0px;
    }}

    QLabel#EmptyStateTitle {{
        color: {t.window_text.name()};
        font-size: 13px;
        font-weight: 600;
    }}

    QLabel#EmptyStateHint {{
        color: {t.muted_text.name()};
        font-size: 12px;
    }}

    QFrame#EmptyStateFrame {{
        background-color: {t.surface.name()};
        border: 1px solid {t.border.name()};
        border-radius: 8px;
    }}

    QLabel#StatusBadgeOk {{
        background-color: {rgba(t.ok, 0.16)};
        color: {t.ok.name()};
        border: 1px solid {rgba(t.ok, 0.35)};
        border-radius: 8px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 600;
    }}

    QLabel#StatusBadgeWarn {{
        background-color: {rgba(t.warn, 0.16)};
        color: {t.warn.name()};
        border: 1px solid {rgba(t.warn, 0.35)};
        border-radius: 8px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 600;
    }}

    QLabel#StatusBadgeErr {{
        background-color: {rgba(t.error, 0.16)};
        color: {t.error.name()};
        border: 1px solid {rgba(t.error, 0.35)};
        border-radius: 8px;
        padding: 2px 8px;
        font-size: 11px;
        font-weight: 600;
    }}

    QTabWidget#SettingsTabs::pane {{
        background-color: {t.window.name()};
        border: 1px solid {t.border.name()};
        border-radius: 8px;
        padding: 6px;
        top: -1px;
    }}

    QTabWidget#SettingsTabs QTabBar::tab {{
        background-color: transparent;
        color: {t.muted_text.name()};
        border: 1px solid transparent;
        border-bottom: none;
        border-top-left-radius: 6px;
        border-top-right-radius: 6px;
        padding: 6px 14px;
        font-size: 12px;
        font-weight: 500;
    }}

    QTabWidget#SettingsTabs QTabBar::tab:hover {{
        color: {t.window_text.name()};
    }}

    QTabWidget#SettingsTabs QTabBar::tab:selected {{
        background-color: {t.surface.name()};
        color: {t.window_text.name()};
        border-color: {t.border.name()};
        font-weight: 600;
    }}

    QGroupBox {{
        font-weight: 600;
        border: 1px solid {t.border.name()};
        border-radius: 8px;
        margin-top: 10px;
        padding: 10px 10px 8px 10px;
    }}

    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 10px;
        padding: 0 5px;
        color: {t.muted_text.name()};
        font-size: 11px;
    }}

    QProgressBar#PoolBar {{
        background-color: {rgba(t.window_text, 0.12 if t.is_dark else 0.10)};
        border: none;
        border-radius: 3px;
        min-height: 7px;
        max-height: 7px;
    }}

    QProgressBar#PoolBar[low="false"]::chunk {{
        background-color: {t.ok.name()};
        border-radius: 3px;
    }}

    QProgressBar#PoolBar[low="true"]::chunk {{
        background-color: {t.warn.name()};
        border-radius: 3px;
    }}

    QDialog QPushButton {{
        background-color: {t.surface_alt.name()};
        color: {t.window_text.name()};
        border: 1px solid {t.border.name()};
        border-radius: 6px;
        padding: 5px 12px;
        font-size: 12px;
        min-height: 20px;
    }}

    QDialog QPushButton:hover {{
        background-color: {btn_hover.name()};
        border-color: {rgba(t.window_text, 0.28)};
    }}

    QDialog QPushButton:pressed {{
        background-color: {btn_press.name()};
    }}

    QDialog QPushButton:disabled {{
        color: {t.muted_text.name()};
        background-color: {rgba(t.surface_alt, 0.45)};
    }}

    QDialog QLineEdit {{
        background-color: {t.surface.name()};
        color: {t.window_text.name()};
        border: 1px solid {t.border.name()};
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 12px;
        min-height: 20px;
    }}

    QDialog QLineEdit:focus {{
        border-color: {t.accent.name()};
    }}

    QDialog QLineEdit:disabled {{
        color: {t.muted_text.name()};
        background-color: {rgba(t.surface, 0.5)};
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 4px 2px 4px 0px;
    }}

    QScrollBar::handle:vertical {{
        background: {rgba(t.window_text, 0.22 if t.is_dark else 0.20)};
        border-radius: 3px;
        min-height: 24px;
    }}

    QScrollBar::handle:vertical:hover {{
        background: {rgba(t.window_text, 0.36 if t.is_dark else 0.34)};
    }}

    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        height: 0px;
    }}
    """
