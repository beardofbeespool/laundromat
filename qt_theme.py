"""Qt look for the native app's own windows (save dialog, folder picker, message boxes): the same btop-style themes as the page.

The palettes below mirror the CSS variables in laundromat.html. The page tells the app when the theme changes (/native/theme), and
apply_theme() restyles every Qt window opened afterwards. The window TITLE BAR itself is drawn by the desktop, not by Qt.
"""
import os

FONT = '"JetBrains Mono","Fira Code","Cascadia Code","DejaVu Sans Mono",monospace'

PALETTES = {
    # the page's CSS variables, one-to-one (tests compare them): bg fg dim b0 acc hot sel selfg r + per-panel borders + meter gradient
    "kvm": dict(bg="#000000", fg="#d9d9d9", dim="#767676", b0="#9a9a9a", acc="#f2f2f2", hot="#ff6b6b", sel="#d0806f", selfg="#000000", r=9, frame="#8aa561",
                panels=dict(dirty="#9a9a9a", clean="#8aa561", stats="#9170d6", win="#d0806f", act="#5fa8b8", con="#767676"),
                g=["#35c07a", "#8bd04a", "#e2d24a", "#f0a03a", "#ef5350"]),
    "navy": dict(bg="#1a1d2d", fg="#c9cee6", dim="#656b91", b0="#cfd3e8", acc="#dfe3f7", hot="#7d8fe0", sel="#ff5fa2", selfg="#1a1d2d", r=11, frame="#cfd3e8",
                 panels=dict(dirty="#cfd3e8", clean="#cfd3e8", stats="#cfd3e8", win="#cfd3e8", act="#cfd3e8", con="#656b91"),
                 g=["#6ee7a8", "#8fe3c4", "#a9a4f2", "#d98bd8", "#ff6fa8"]),
    "phosphor": dict(bg="#030905", fg="#b6f5c8", dim="#3d7a54", b0="#2c8a55", acc="#5dff9a", hot="#e6ff6b", sel="#5dff9a", selfg="#04140a", r=0, frame="#3fdc7a",
                     panels=dict(dirty="#2c8a55", clean="#3fdc7a", stats="#2c8a55", win="#2c8a55", act="#2c8a55", con="#256b44"),
                     g=["#1fb6a8", "#3fdc6e", "#d7e04a", "#f0a53a", "#f0535a"]),
    "amber": dict(bg="#0a0600", fg="#ffcf7a", dim="#8a6a2c", b0="#8a6420", acc="#ffb000", hot="#ffe08a", sel="#ffb000", selfg="#120a00", r=0, frame="#ffb000",
                  panels=dict(dirty="#8a6420", clean="#ffb000", stats="#8a6420", win="#8a6420", act="#8a6420", con="#6b4d18"),
                  g=["#ffd36b", "#ffc247", "#ffb000", "#ff8a1f", "#ff4d2e"]),
}
CURRENT = {"name": "kvm"}


def current():
    """The active theme's palette (dialogs opened after a theme switch pick it up)."""
    return PALETTES.get(CURRENT["name"]) or PALETTES["kvm"]


def set_theme(name):
    CURRENT["name"] = name if name in PALETTES else "kvm"
    return qss(CURRENT["name"])


def _rgba(hex_color, a):
    h = hex_color.lstrip("#")
    return "rgba(%d,%d,%d,%.2f)" % (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


def qss(name="kvm"):
    """Application-wide stylesheet for the given theme (falls back to kvm)."""
    p = dict(PALETTES.get(name) or PALETTES["kvm"])
    p["font"] = FONT
    p["hover"] = _rgba(p["sel"], 0.30)
    p["dimline"] = _rgba(p["dim"], 0.55)
    return """
QWidget { background: %(bg)s; color: %(fg)s; font-family: %(font)s; font-size: 13px; selection-background-color: %(sel)s; selection-color: %(selfg)s; }
QDialog, QMessageBox { border: 1px solid %(frame)s; border-radius: %(r)spx; }
QLabel { background: transparent; color: %(fg)s; }
QLineEdit, QComboBox, QSpinBox, QTextEdit, QPlainTextEdit { background: %(bg)s; border: 1px solid %(b0)s; border-radius: %(r)spx; padding: 3px 8px; color: %(fg)s; }
QLineEdit:focus, QComboBox:focus { border: 1px solid %(acc)s; }
QComboBox::drop-down { border: 0; width: 22px; }
QComboBox QAbstractItemView { background: %(bg)s; border: 1px solid %(b0)s; outline: 0; selection-background-color: %(sel)s; selection-color: %(selfg)s; }
QPushButton, QToolButton { background: transparent; border: 1px solid %(b0)s; border-radius: %(r)spx; padding: 4px 14px; color: %(fg)s; }
QToolButton { padding: 3px 8px; }
QPushButton:hover, QToolButton:hover { background: %(hover)s; color: %(acc)s; border-color: %(sel)s; }
QPushButton:default { border: 1px solid %(acc)s; color: %(acc)s; }
QPushButton:default:hover { color: %(acc)s; }
QPushButton:disabled, QToolButton:disabled { color: %(dim)s; border-color: %(dim)s; background: transparent; }
QListView, QTreeView, QTableView, QAbstractItemView { background: %(bg)s; border: 1px solid %(b0)s; border-radius: %(r)spx; alternate-background-color: %(bg)s; outline: 0; }
QListView::item:selected, QTreeView::item:selected, QTableView::item:selected { background: %(sel)s; color: %(selfg)s; }
QListView::item:hover, QTreeView::item:hover { background: %(hover)s; }
QHeaderView { background: %(bg)s; border: 0; border-radius: 0; }
QHeaderView::section { background: %(bg)s; color: %(acc)s; border: 0; border-bottom: 1px dashed %(dimline)s; padding: 3px 8px; }
QScrollBar:vertical { background: transparent; width: 11px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 0; }
QScrollBar::handle:vertical { background: %(dimline)s; border-radius: 5px; min-height: 28px; }
QScrollBar::handle:horizontal { background: %(dimline)s; border-radius: 5px; min-width: 28px; }
QScrollBar::handle:hover { background: %(dim)s; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: %(dimline)s; width: 1px; height: 1px; }
QMenu { background: %(bg)s; border: 1px solid %(b0)s; padding: 3px; }
QMenu::item { padding: 4px 18px; }
QMenu::item:selected { background: %(hover)s; color: %(acc)s; }
QMenu::separator { height: 1px; background: %(dimline)s; margin: 3px 6px; }
QCheckBox::indicator, QRadioButton::indicator { width: 12px; height: 12px; border: 1px solid %(b0)s; background: %(bg)s; }
QCheckBox::indicator:checked, QRadioButton::indicator:checked { background: %(acc)s; }
QToolTip { background: %(bg)s; color: %(fg)s; border: 1px solid %(acc)s; padding: 3px; }
QFrame[frameShape="4"], QFrame[frameShape="5"] { color: %(dimline)s; background: %(dimline)s; }
""" % p


def title(text):
    """btop-style window title."""
    return "┤ %s ├" % text


def styled_filedialog(parent, text, start=None, mode="save", filters=None):
    """One factory for EVERY file dialog: our own picker (qt_widgets.LmFileDialog), built from the page's design pieces.
    mode: save | files | file | dir.  Returns a dialog that has NOT been executed."""
    from qt_widgets import LmFileDialog
    return LmFileDialog(parent, text, start, mode, filters)


def show_front(dlg):
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
