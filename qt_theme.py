"""Qt look for the native app's own windows (save dialog, folder picker, message boxes): the same btop-style themes as the page.

The palettes below mirror the CSS variables in laundromat.html. The page tells the app when the theme changes (/native/theme), and
apply_theme() restyles every Qt window opened afterwards. The window TITLE BAR itself is drawn by the desktop, not by Qt.
"""
import os

FONT = '"JetBrains Mono","Fira Code","Cascadia Code","DejaVu Sans Mono",monospace'

PALETTES = {
    #            window bg    text       dim        border     accent     hot        selection  sel text   dialog frame radius
    "kvm":      dict(bg="#000000", fg="#d9d9d9", dim="#767676", b0="#9a9a9a", acc="#f2f2f2", hot="#ff6b6b", sel="#d0806f", selfg="#000000", frame="#8aa561", r=9),
    "navy":     dict(bg="#1a1d2d", fg="#c9cee6", dim="#656b91", b0="#cfd3e8", acc="#dfe3f7", hot="#7d8fe0", sel="#ff5fa2", selfg="#1a1d2d", frame="#cfd3e8", r=11),
    "phosphor": dict(bg="#030905", fg="#b6f5c8", dim="#3d7a54", b0="#2c8a55", acc="#5dff9a", hot="#e6ff6b", sel="#5dff9a", selfg="#04140a", frame="#3fdc7a", r=0),
    "amber":    dict(bg="#0a0600", fg="#ffcf7a", dim="#8a6a2c", b0="#8a6420", acc="#ffb000", hot="#ffe08a", sel="#ffb000", selfg="#120a00", frame="#ffb000", r=0),
}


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
QPushButton:hover, QToolButton:hover { background: %(sel)s; color: %(selfg)s; border-color: %(sel)s; }
QPushButton:default { border: 1px solid %(acc)s; color: %(acc)s; }
QPushButton:default:hover { color: %(selfg)s; }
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
QMenu::item:selected { background: %(sel)s; color: %(selfg)s; }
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
    """One factory for EVERY file dialog: Qt's own (non-native) dialog, always above the app window, themed by the app stylesheet.
    mode: save | files | file | dir.  Returns a QFileDialog that has NOT been executed."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QFileDialog
    dlg = QFileDialog(parent, title(text))
    dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    if mode == "save":
        dlg.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    elif mode == "files":
        dlg.setFileMode(QFileDialog.FileMode.ExistingFiles)
    elif mode == "file":
        dlg.setFileMode(QFileDialog.FileMode.ExistingFile)
    elif mode == "dir":
        dlg.setFileMode(QFileDialog.FileMode.Directory)
        dlg.setOption(QFileDialog.Option.ShowDirsOnly, True)
    if filters:
        dlg.setNameFilters(filters)
    d = start or os.path.expanduser("~")
    while d and not os.path.isdir(d):
        d = os.path.dirname(d)
    dlg.setDirectory(d or os.path.expanduser("~"))
    dlg.resize(820, 520)
    return dlg


def show_front(dlg):
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
