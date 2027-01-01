"""Palette-aware theme tokens and typography resolution."""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPalette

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
