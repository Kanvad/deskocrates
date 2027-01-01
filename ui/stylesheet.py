"""Palette-aware QSS stylesheet builder."""

from __future__ import annotations

from PyQt6.QtGui import QPalette

from ui.theme import (
    MONO_FONT_CANDIDATES,
    UI_FONT_CANDIDATES,
    blend_colors,
    derive_tokens,
    resolve_font_family,
    rgba,
)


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
