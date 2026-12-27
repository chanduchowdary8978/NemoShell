"""Dark and light palettes and the Qt stylesheet built from them."""
from __future__ import annotations

PALETTES = {
    "dark": {"bg": "#0f1115", "surface": "#171a21", "raised": "#1e222b", "border": "#2a2f3a", "text": "#e9ecf2",
             "muted": "#8b93a5", "accent": "#5b8cff", "accent_hover": "#7aa2ff", "accent_text": "#ffffff",
             "ok": "#4cc38a", "warn": "#e5a84b", "error": "#ef6b6b", "select": "#2c3a5c"},
    "light": {"bg": "#f4f5f8", "surface": "#ffffff", "raised": "#eef0f5", "border": "#d9dce5", "text": "#1b1e27",
              "muted": "#667085", "accent": "#2f62e8", "accent_hover": "#4a78f0", "accent_text": "#ffffff",
              "ok": "#1f9d63", "warn": "#b7791f", "error": "#d33f3f", "select": "#d6e2ff"},
}


def palette(name: str) -> dict[str, str]:
    return PALETTES.get(name, PALETTES["dark"])


def main_stylesheet(name: str) -> str:
    c = palette(name)
    return f"""
* {{ font-family: 'Segoe UI Variable Text','Segoe UI',sans-serif; font-size: 10pt; }}
QMainWindow, QWidget#root, QStackedWidget, QWidget#page {{ background:{c['bg']}; color:{c['text']}; }}
QWidget {{ color:{c['text']}; }}
QLabel#title {{ font-size:17pt; font-weight:600; }}
QLabel#h2 {{ font-size:12pt; font-weight:600; }}
QLabel#muted {{ color:{c['muted']}; }}
QLabel#pill {{ background:{c['raised']}; border:1px solid {c['border']}; border-radius:10px; padding:3px 10px; color:{c['muted']}; }}
QListWidget#nav {{ background:{c['surface']}; border:0; border-right:1px solid {c['border']}; padding:10px 6px; outline:0; }}
QListWidget#nav::item {{ padding:10px 14px; border-radius:8px; margin:2px 0; color:{c['muted']}; }}
QListWidget#nav::item:selected {{ background:{c['select']}; color:{c['text']}; }}
QListWidget#nav::item:hover:!selected {{ background:{c['raised']}; }}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QTableWidget {{
  background:{c['surface']}; border:1px solid {c['border']}; border-radius:8px; padding:7px 9px;
  selection-background-color:{c['accent']}; selection-color:{c['accent_text']}; }}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border:1px solid {c['accent']}; }}
QListWidget::item {{ padding:5px; border-radius:6px; }}
QListWidget::item:selected {{ background:{c['select']}; color:{c['text']}; }}
QHeaderView::section {{ background:{c['raised']}; border:0; padding:6px; color:{c['muted']}; }}
QPushButton {{ background:{c['raised']}; border:1px solid {c['border']}; border-radius:8px; padding:7px 14px; }}
QPushButton:hover {{ border-color:{c['accent']}; }}
QPushButton:disabled {{ color:{c['muted']}; }}
QPushButton#primary {{ background:{c['accent']}; color:{c['accent_text']}; border:0; font-weight:600; }}
QPushButton#primary:hover {{ background:{c['accent_hover']}; }}
QPushButton#danger {{ color:{c['error']}; }}
QTabWidget::pane {{ border:1px solid {c['border']}; border-radius:8px; top:-1px; }}
QTabBar::tab {{ background:transparent; padding:8px 16px; color:{c['muted']}; border-bottom:2px solid transparent; }}
QTabBar::tab:selected {{ color:{c['text']}; border-bottom:2px solid {c['accent']}; }}
QCheckBox {{ spacing:8px; }}
QScrollBar:vertical {{ background:transparent; width:10px; }}
QScrollBar::handle:vertical {{ background:{c['border']}; border-radius:5px; min-height:24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height:0; }}
QToolTip {{ background:{c['raised']}; color:{c['text']}; border:1px solid {c['border']}; }}
"""


def bar_stylesheet(name: str) -> str:
    c = palette(name)
    return f"""
QFrame#bar {{ background:{c['surface']}; border:1px solid {c['border']}; border-radius:16px; }}
QLineEdit#barInput {{ background:transparent; border:0; font-size:14pt; padding:6px 4px; color:{c['text']}; }}
QLabel#barStatus {{ color:{c['muted']}; font-size:9pt; padding:0 6px; }}
QLabel#barBadge {{ color:{c['muted']}; font-size:8.5pt; background:{c['raised']}; border-radius:8px; padding:2px 8px; }}
QLabel#barRec {{ color:{c['error']}; font-weight:600; font-size:9pt; }}
QPlainTextEdit#barDetail {{ background:{c['raised']}; border:0; border-radius:10px; padding:8px; font-family:'Cascadia Mono',Consolas,monospace; font-size:9.5pt; color:{c['text']}; }}
QPushButton#barMic {{ background:transparent; border:0; font-size:13pt; padding:2px 8px; border-radius:10px; }}
QPushButton#barMic:hover {{ background:{c['raised']}; }}
QPushButton#barMic[recording="true"] {{ background:{c['error']}; color:#fff; }}
QListView {{ background:{c['surface']}; border:1px solid {c['border']}; border-radius:8px; padding:4px; color:{c['text']}; }}
"""
