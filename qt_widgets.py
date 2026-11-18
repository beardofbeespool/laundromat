"""The app's own Qt windows, built from the same pieces as the main screen (laundromat.html):

  Panel        a rounded box with a coloured border and the title set INTO the top border:  ┤ ²title ├   (red hotkey letter)
  ActButton    an "actions" row: red hotkey letter + label, solid selection colour on hover (painted by us, so text never vanishes)
  GlyphButton  small bordered text glyph (← → ↑ +) instead of Qt's tiny dark icons
  LmFileDialog the file / folder picker (save | files | file | dir): places, files, actions and name panels, Alt+letter shortcuts
  LmMessage    ask / info / error boxes

All colours come from qt_theme.current() (the page's CSS variables, one to one).
"""
import fnmatch
import os
import re

from PyQt6.QtCore import QDir, QFileInfo, QPointF, QRectF, QSize, QStandardPaths, QStorageInfo, Qt, QTimer
from PyQt6.QtGui import (QColor, QFileSystemModel, QFont, QFontMetrics, QIcon, QKeySequence, QLinearGradient,
                         QPainter, QPainterPath, QPen, QPixmap, QShortcut)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDialog, QFileIconProvider, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QTreeView, QVBoxLayout, QWidget)

import qt_theme

FAMILIES = ["JetBrains Mono", "Fira Code", "Cascadia Code", "DejaVu Sans Mono", "monospace"]


def mono(px=13, bold=False):
    f = QFont()
    f.setFamilies(FAMILIES)
    f.setPixelSize(px)
    f.setBold(bold)
    f.setStyleHint(QFont.StyleHint.Monospace)
    return f


def col(name):
    return QColor(qt_theme.current()[name])


def panel_col(key):
    return QColor(qt_theme.current()["panels"].get(key, qt_theme.current()["b0"]))


# ------------------------------------------------------------------ pure helpers (unit-tested)
def parse_filters(filters):
    """["Photos (*.jpg *.png)", "All files (*)"] -> [("Photos", ["*.jpg","*.png"]), ("All files", ["*"])]"""
    out = []
    for f in filters or []:
        m = re.match(r"^(.*?)\s*\(([^)]*)\)\s*$", f)
        if m:
            pats = [p for p in m.group(2).split() if p]
            out.append((m.group(1).strip() or "files", pats or ["*"]))
        else:
            out.append((f, ["*"]))
    return out or [("All files", ["*"])]


def places():
    """[(label, path)] for the sidebar: home and the usual folders that exist, the root, and mounted drives."""
    home = os.path.expanduser("~")
    out = [("home", home)]
    SP = QStandardPaths.StandardLocation
    for label, loc in (("desktop", SP.DesktopLocation), ("documents", SP.DocumentsLocation), ("downloads", SP.DownloadLocation),
                       ("pictures", SP.PicturesLocation), ("videos", SP.MoviesLocation), ("music", SP.MusicLocation)):
        p = QStandardPaths.writableLocation(loc)
        if p and os.path.isdir(p) and os.path.abspath(p) != os.path.abspath(home) and all(p != q for _, q in out):
            out.append((label, p))
    out.append(("/ (root)", "/"))
    try:
        for v in QStorageInfo.mountedVolumes():
            p = v.rootPath()
            if v.isValid() and v.isReady() and not v.isRoot() and p.startswith(("/media", "/run/media", "/mnt")):
                out.append(((v.displayName() or os.path.basename(p) or p)[:22], p))
    except Exception:  # noqa: BLE001
        pass
    return out


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0


# ------------------------------------------------------------------ icons: drawn by us in theme colours, big enough to read
class ThemedIcons(QFileIconProvider):
    """Folder / file / image / archive icons drawn as clear outlines in the theme's colours (Qt's own icons are tiny and dark)."""
    IMG = {"jpg", "jpeg", "jpe", "png", "webp", "gif", "bmp", "tif", "tiff", "heic", "heif", "avif"}
    ARC = {"zip", "tar", "gz", "xz", "7z", "rar", "bz2", "zst"}

    def _pix(self, kind, over=None):
        p = QPixmap(18, 18)
        p.fill(Qt.GlobalColor.transparent)
        g = QPainter(p)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(col("acc"), 1.4)
        if kind == "folder":
            c = panel_col("clean") if qt_theme.current()["panels"]["clean"] != qt_theme.current()["panels"]["dirty"] else col("acc")
            g.setPen(QPen(over or c, 1.5))
            path = QPainterPath()
            path.moveTo(2, 5)
            path.lineTo(7, 5)
            path.lineTo(9, 7)
            path.lineTo(16, 7)
            path.lineTo(16, 15)
            path.lineTo(2, 15)
            path.closeSubpath()
            g.drawPath(path)
        elif kind in ("file", "image", "archive", "drive"):
            c = {"file": col("dim"), "image": panel_col("act"), "archive": panel_col("win"), "drive": col("acc")}[kind]
            if kind == "file":
                c = col("fg")
            g.setPen(QPen(over or c, 1.4))
            if kind == "drive":
                g.drawRoundedRect(QRectF(2, 5, 14, 9), 2, 2)
                g.drawLine(5, 11, 8, 11)
            else:
                path = QPainterPath()
                path.moveTo(4, 2)
                path.lineTo(11, 2)
                path.lineTo(15, 6)
                path.lineTo(15, 16)
                path.lineTo(4, 16)
                path.closeSubpath()
                g.drawPath(path)
                if kind == "image":
                    g.drawLine(6, 13, 9, 9)
                    g.drawLine(9, 9, 11, 12)
                    g.drawLine(11, 12, 13, 10)
                elif kind == "archive":
                    for y in (6, 9, 12):
                        g.drawLine(8, y, 11, y)
                else:
                    g.drawLine(6, 9, 12, 9)
                    g.drawLine(6, 12, 12, 12)
        g.end()
        return p

    def _icon(self, kind):
        ic = QIcon()
        ic.addPixmap(self._pix(kind), QIcon.Mode.Normal)
        ic.addPixmap(self._pix(kind, col("selfg")), QIcon.Mode.Selected)   # dark strokes on the selection bar
        return ic

    def icon(self, arg):
        try:
            if isinstance(arg, QFileInfo):
                if arg.isDir():
                    return self._icon("folder")
                s = arg.suffix().lower()
                return self._icon("image" if s in self.IMG else "archive" if s in self.ARC else "file")
            if arg == QFileIconProvider.IconType.Folder:
                return self._icon("folder")
            if arg in (QFileIconProvider.IconType.Drive, QFileIconProvider.IconType.Computer):
                return self._icon("drive")
        except Exception:  # noqa: BLE001
            pass
        return self._icon("file")


# ------------------------------------------------------------------ building blocks
class Panel(QFrame):
    """A box with a coloured rounded border and the title set into the top border: ┤ ²title ├ (hotkey letter in red)."""

    def __init__(self, title="", key="b0", num=None, hot=0, right="", parent=None):
        super().__init__(parent)
        self.title, self.key, self.num, self.hot, self.right = title, key, num, hot, right
        self.setFont(mono(13))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(12, 20, 12, 10)
        self.lay.setSpacing(6)

    def _segments(self):
        th = qt_theme.current()
        border = panel_col(self.key)
        f, small = mono(13), mono(9)
        segs = [("┤", border, f)]
        if self.num is not None:
            segs.append((str(self.num), QColor(th["dim"]), small))
        t = self.title
        if self.hot is not None and 0 <= self.hot < len(t):
            segs += [(t[:self.hot], QColor(th["acc"]), f), (t[self.hot], QColor(th["hot"]), mono(13, True)), (t[self.hot + 1:], QColor(th["acc"]), f)]
        else:
            segs.append((t, QColor(th["acc"]), f))
        segs.append(("├", border, f))
        return [s for s in segs if s[0]]

    def paintEvent(self, _ev):
        th = qt_theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(th["bg"]))
        p.setPen(QPen(panel_col(self.key), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(0.5, 9.5, self.width() - 1, self.height() - 10), th["r"], th["r"])
        fm = QFontMetrics(mono(13))
        base = 1 + fm.ascent()

        def draw(segs, x):
            total = sum(QFontMetrics(f).horizontalAdvance(s) for s, _, f in segs)
            p.fillRect(QRectF(x - 3, 0, total + 6, fm.height() + 2), QColor(th["bg"]))   # the title interrupts the border
            for s, c, f in segs:
                p.setFont(f)
                p.setPen(c)
                p.drawText(QPointF(x, base), s)
                x += QFontMetrics(f).horizontalAdvance(s)
            return total
        draw(self._segments(), 14)
        if self.right:
            f = mono(13)
            segs = [("┤", panel_col(self.key), f), (self.right, QColor(th["dim"]), f), ("├", panel_col(self.key), f)]
            tw = sum(QFontMetrics(ff).horizontalAdvance(s) for s, _, ff in segs)
            draw(segs, self.width() - 14 - tw)


class ActButton(QPushButton):
    """One row of an "actions" list: red hotkey letter + label. Hover = solid selection colour with dark text, painted here."""

    def __init__(self, hot, label, parent=None):
        super().__init__(parent)
        self.hot, self.label, self._hover = hot, label, False
        self.setFont(mono(13))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumHeight(24)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        return QSize(fm.horizontalAdvance(self.hot + "  " + self.label) + 20, 26)

    def paintEvent(self, _ev):
        th = qt_theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        lit = (self._hover or self.isDown()) and self.isEnabled()
        if lit:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(th["sel"]))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0, 0, -1, -1), 3, 3)
        hotc = QColor(th["selfg"]) if lit else QColor(th["hot"])
        fgc = QColor(th["selfg"]) if lit else QColor(th["fg"] if self.isEnabled() else th["dim"])
        fm = QFontMetrics(self.font())
        y = (self.height() - fm.height()) / 2 + fm.ascent()
        p.setFont(mono(13, True))
        p.setPen(hotc)
        p.drawText(QPointF(8, y), self.hot)
        p.setFont(mono(13))
        p.setPen(fgc)
        p.drawText(QPointF(8 + QFontMetrics(mono(13, True)).horizontalAdvance(self.hot) + 10, y), self.label)


class GlyphButton(QPushButton):
    """Small bordered text glyph (← → ↑ +): legible at any size, unlike Qt's stock toolbar icons."""

    def __init__(self, glyph, tip, parent=None):
        super().__init__(parent)
        self.glyph, self._hover = glyph, False
        self.setToolTip(tip)
        self.setFont(mono(15, True))
        self.setFixedSize(32, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _ev):
        th = qt_theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        lit = (self._hover or self.isDown()) and self.isEnabled()
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor(th["sel"]) if lit else Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(th["sel"] if lit else (th["b0"] if self.isEnabled() else th["dim"])), 1))
        p.drawRoundedRect(r, min(th["r"], 6), min(th["r"], 6))
        p.setFont(self.font())
        p.setPen(QColor(th["selfg"] if lit else (th["acc"] if self.isEnabled() else th["dim"])))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.glyph)


def _style(widget):
    widget.setStyleSheet(qt_theme.qss(qt_theme.CURRENT["name"]))
    widget.setFont(mono(13))


# ------------------------------------------------------------------ messages
class LmMessage(QDialog):
    """ask / info / error in a titled panel. Tests set LmMessage.auto_answer to skip the window."""
    auto_answer = None

    def __init__(self, parent, title, text, kind="question", yes="yes", no="no"):
        super().__init__(parent)
        _style(self)
        self.setWindowTitle(qt_theme.title(title))
        self.setModal(True)
        key, glyph = {"question": ("act", "?"), "info": ("clean", "i"), "warning": ("win", "!"), "error": ("win", "✗")}.get(kind, ("act", "?"))
        if kind == "error":
            qt_theme.current()
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        panel = Panel(title, key=key, num=None, hot=0)
        root.addWidget(panel)
        row = QHBoxLayout()
        g = QLabel(glyph)
        g.setFont(mono(30, True))
        g.setStyleSheet("color: %s; background: transparent;" % (qt_theme.current()["g"][4] if kind == "error" else qt_theme.current()["panels"][key]))
        g.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        g.setFixedWidth(44)
        lab = QLabel(text)
        lab.setWordWrap(True)
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lab.setMinimumWidth(320)
        lab.setMaximumWidth(560)
        row.addWidget(g)
        row.addWidget(lab, 1)
        panel.lay.addLayout(row)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.result_ok = False
        if kind == "question":
            b_no = ActButton(no[0], no)
            b_yes = ActButton(yes[0], yes)
            b_no.clicked.connect(self.reject)
            b_yes.clicked.connect(self._ok)
            for hot, fn in ((no[0], self.reject), (yes[0], self._ok)):
                QShortcut(QKeySequence("Alt+" + hot.upper()), self, activated=fn)
            for b in (b_yes, b_no):
                b.setMinimumWidth(110)
                btns.addWidget(b)
        else:
            b = ActButton("o", "ok")
            b.clicked.connect(self._ok)
            b.setMinimumWidth(110)
            QShortcut(QKeySequence("Alt+O"), self, activated=self._ok)
            btns.addWidget(b)
        panel.lay.addLayout(btns)

    def _ok(self):
        self.result_ok = True
        self.accept()

    @classmethod
    def _run(cls, *a, **k):
        if cls.auto_answer is not None:
            return bool(cls.auto_answer)
        d = cls(*a, **k)
        d.exec()
        return d.result_ok

    @classmethod
    def ask(cls, parent, title, text, yes="yes", no="no"):
        return cls._run(parent, title, text, "question", yes, no)

    @classmethod
    def info(cls, parent, title, text):
        return cls._run(parent, title, text, "info")

    @classmethod
    def error(cls, parent, title, text):
        return cls._run(parent, title, text, "error")


class LmPrompt(QDialog):
    """A one-line text prompt (new folder name)."""

    def __init__(self, parent, title, label, default=""):
        super().__init__(parent)
        _style(self)
        self.setWindowTitle(qt_theme.title(title))
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        panel = Panel(title, key="act", hot=0)
        root.addWidget(panel)
        panel.lay.addWidget(QLabel(label))
        self.edit = QLineEdit(default)
        self.edit.setMinimumWidth(360)
        self.edit.returnPressed.connect(self.accept)
        panel.lay.addWidget(self.edit)
        row = QHBoxLayout()
        row.addStretch(1)
        c = ActButton("c", "cancel")
        o = ActButton("o", "create")
        c.clicked.connect(self.reject)
        o.clicked.connect(self.accept)
        for b in (o, c):
            b.setMinimumWidth(110)
            row.addWidget(b)
        panel.lay.addLayout(row)
        self.edit.selectAll()

    @staticmethod
    def get(parent, title, label, default=""):
        d = LmPrompt(parent, title, label, default)
        return d.edit.text().strip() if d.exec() else None


# ------------------------------------------------------------------ the picker
class LmFileDialog(QDialog):
    """File / folder picker with the main screen's look. API like QFileDialog where the app needs it:
    exec(), show(), selectedFiles(), selectFile(name), setDirectory(path)."""

    def __init__(self, parent, text, start=None, mode="save", filters=None):
        super().__init__(parent)
        _style(self)
        self.mode = mode
        self._selected = []
        self._hist, self._hi = [], -1
        self._show_hidden = False
        self.setWindowTitle(qt_theme.title(text))
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.resize(940, 580)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 8)
        root.setSpacing(10)

        # ---- top panel: title + path row
        what = {"save": "save", "files": "open", "file": "open", "dir": "choose folder"}[mode]
        self.top = Panel(text, key="b0", num=0, hot=0)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.b_back = GlyphButton("←", "back")
        self.b_fwd = GlyphButton("→", "forward")
        self.b_up = GlyphButton("↑", "up one level")
        self.b_new = GlyphButton("+", "new folder")
        self.path = QLineEdit()
        self.path.setFont(mono(13))
        self.path.returnPressed.connect(self._path_entered)
        for w in (self.b_back, self.b_fwd, self.b_up):
            row.addWidget(w)
        row.addWidget(self.path, 1)
        row.addWidget(self.b_new)
        self.top.lay.addLayout(row)
        root.addWidget(self.top)

        # ---- middle: places | files | actions
        mid = QHBoxLayout()
        mid.setSpacing(12)
        self.places_panel = Panel("places", key="dirty", num=1, hot=0)
        self.places_panel.setFixedWidth(190)
        self.places = QListWidget()
        self.places.setFrameShape(QFrame.Shape.NoFrame)
        self.icons = ThemedIcons()
        for label, p in places():
            it = QListWidgetItem(self.icons.icon(QFileIconProvider.IconType.Drive if label.startswith("/") else QFileIconProvider.IconType.Folder), label)
            it.setData(Qt.ItemDataRole.UserRole, p)
            self.places.addItem(it)
        self.places.itemClicked.connect(lambda it: self.navigate(it.data(Qt.ItemDataRole.UserRole)))
        self.places_panel.lay.addWidget(self.places)
        mid.addWidget(self.places_panel)

        self.files_panel = Panel("files", key="clean", num=2, hot=0, right="")
        self.model = QFileSystemModel(self)
        self.model.setIconProvider(self.icons)
        self.model.setReadOnly(True)
        self.model.setNameFilterDisables(False)
        self.view = QTreeView()
        self.view.setModel(self.model)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setRootIsDecorated(False)
        self.view.setItemsExpandable(False)
        self.view.setUniformRowHeights(True)
        self.view.setSortingEnabled(True)
        self.view.setIconSize(QSize(18, 18))
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if mode == "files" else QAbstractItemView.SelectionMode.SingleSelection)
        self.view.setColumnHidden(2, True)
        hdr = self.view.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hdr.resizeSection(1, 90)
        hdr.resizeSection(3, 150)
        self.view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.view.doubleClicked.connect(self._double)
        self.view.clicked.connect(self._clicked)
        self.view.selectionModel().selectionChanged.connect(lambda *_: self._sync_name())
        self.files_panel.lay.addWidget(self.view)
        mid.addWidget(self.files_panel, 1)

        self.act_panel = Panel("actions", key="act", hot=0)
        self.act_panel.setFixedWidth(200)
        primary = {"save": ("s", "save"), "files": ("o", "open"), "file": ("o", "open"), "dir": ("o", "choose folder")}[mode]
        self.b_ok = ActButton(*primary)
        self.b_newf = ActButton("n", "new folder")
        self.b_upa = ActButton("u", "up one level")
        self.b_home = ActButton("m", "home")
        self.b_hid = ActButton("h", "show hidden files")
        self.b_cancel = ActButton("c", "cancel")
        for b in (self.b_ok, self.b_newf, self.b_upa, self.b_home, self.b_hid):
            self.act_panel.lay.addWidget(b)
        self.act_panel.lay.addStretch(1)
        self.act_panel.lay.addWidget(self.b_cancel)
        mid.addWidget(self.act_panel)
        root.addLayout(mid, 1)

        # ---- bottom: name + filter
        self.name_panel = Panel({"save": "file name", "files": "selected", "file": "selected", "dir": "folder"}[mode], key="win", num=3, hot=0)
        nrow = QHBoxLayout()
        nrow.setSpacing(8)
        self.name = QLineEdit()
        self.name.setFont(mono(13))
        self.name.returnPressed.connect(self._confirm)
        if mode != "save":
            self.name.setReadOnly(True)
        nrow.addWidget(self.name, 1)
        self.filters = parse_filters(filters)
        self.filter_box = QComboBox()
        self.filter_box.setMinimumWidth(260)
        for label, pats in self.filters:
            self.filter_box.addItem("%s  (%s)" % (label, " ".join(pats)))
        self.filter_box.currentIndexChanged.connect(self._apply_filter)
        if mode != "dir" and len(self.filters) > 0:
            nrow.addWidget(self.filter_box)
        self.name_panel.lay.addLayout(nrow)
        root.addWidget(self.name_panel)

        foot = QLabel("alt+letter = action   ·   enter = ok   ·   esc = cancel   ·   double-click opens a folder")
        foot.setStyleSheet("color: %s; background: transparent; font-size: 12px;" % qt_theme.current()["dim"])
        root.addWidget(foot)

        # ---- wiring
        self.b_back.clicked.connect(self.go_back)
        self.b_fwd.clicked.connect(self.go_forward)
        for b in (self.b_up, self.b_upa):
            b.clicked.connect(self.go_up)
        for b in (self.b_new, self.b_newf):
            b.clicked.connect(self.new_folder)
        self.b_home.clicked.connect(lambda: self.navigate(os.path.expanduser("~")))
        self.b_hid.clicked.connect(self.toggle_hidden)
        self.b_ok.clicked.connect(self._confirm)
        self.b_cancel.clicked.connect(self.reject)
        for hot, fn in ((primary[0], self._confirm), ("n", self.new_folder), ("u", self.go_up), ("m", lambda: self.navigate(os.path.expanduser("~"))),
                        ("h", self.toggle_hidden), ("c", self.reject)):
            QShortcut(QKeySequence("Alt+" + hot.upper()), self, activated=fn)
        self._apply_filter()
        self._apply_model_filter()
        d = start or os.path.expanduser("~")
        while d and not os.path.isdir(d):
            d = os.path.dirname(d)
        self.navigate(d or os.path.expanduser("~"))

    # ---- navigation
    def cwd(self):
        return self._hist[self._hi] if 0 <= self._hi < len(self._hist) else os.path.expanduser("~")

    def navigate(self, path, record=True):
        path = os.path.abspath(path)
        if not os.path.isdir(path):
            return
        if record:
            self._hist = self._hist[:self._hi + 1] + [path]
            self._hi = len(self._hist) - 1
        self.model.setRootPath(path)
        self.view.setRootIndex(self.model.index(path))
        self.path.setText(path)
        self.view.clearSelection()
        if self.mode == "dir":
            self.name.setText(path)
        elif self.mode != "save":
            self.name.setText("")
        self.b_back.setEnabled(self._hi > 0)
        self.b_fwd.setEnabled(self._hi < len(self._hist) - 1)
        self.b_up.setEnabled(path != "/")
        self.files_panel.right = "/".join(path.rstrip("/").split("/")[-2:]) if path != "/" else "/"
        self.files_panel.update()

    setDirectory = navigate

    def go_back(self):
        if self._hi > 0:
            self._hi -= 1
            self.navigate(self._hist[self._hi], record=False)

    def go_forward(self):
        if self._hi < len(self._hist) - 1:
            self._hi += 1
            self.navigate(self._hist[self._hi], record=False)

    def go_up(self):
        self.navigate(os.path.dirname(self.cwd().rstrip("/")) or "/")

    def toggle_hidden(self):
        self._show_hidden = not self._show_hidden
        self.b_hid.label = "hide hidden files" if self._show_hidden else "show hidden files"
        self.b_hid.update()
        self._apply_model_filter()

    def _apply_model_filter(self):
        f = QDir.Filter.NoDotAndDotDot | QDir.Filter.AllDirs
        if self._show_hidden:   # (never OR in QDir.NoFilter: it is -1, i.e. every flag including Hidden)
            f |= QDir.Filter.Hidden
        if self.mode != "dir":
            f |= QDir.Filter.Files
        self.model.setFilter(f)

    def _apply_filter(self, *_):
        i = max(0, self.filter_box.currentIndex())
        pats = self.filters[i][1] if i < len(self.filters) else ["*"]
        self.model.setNameFilters([] if pats == ["*"] else pats)

    def new_folder(self):
        name = LmPrompt.get(self, "new folder", "name of the new folder in\n" + self.cwd(), "New folder")
        if not name:
            return
        self.create_folder(name)

    def create_folder(self, name):
        name = os.path.basename(name.strip().rstrip("/"))
        if not name or name in (".", ".."):
            return None
        p = os.path.join(self.cwd(), name)
        try:
            os.makedirs(p, exist_ok=True)
        except OSError as e:
            LmMessage.error(self, "could not create the folder", str(e))
            return None
        self.navigate(p)
        return p

    def _path_entered(self):
        t = os.path.expanduser(self.path.text().strip())
        if os.path.isdir(t):
            self.navigate(t)
        elif os.path.isfile(t) and self.mode != "dir":
            self.navigate(os.path.dirname(t))
            if self.mode == "save":
                self.name.setText(os.path.basename(t))
            else:
                self._selected = [t]
                self.accept()
        else:
            self.path.setText(self.cwd())

    # ---- selection
    def _paths(self):
        rows = self.view.selectionModel().selectedRows(0)
        return [self.model.filePath(i) for i in rows]

    def _sync_name(self):
        ps = self._paths()
        if self.mode == "files":
            fs = [p for p in ps if os.path.isfile(p)]
            self.name.setText(os.path.basename(fs[0]) if len(fs) == 1 else ("%d files selected" % len(fs) if fs else ""))
        elif self.mode == "file":
            self.name.setText(os.path.basename(ps[0]) if ps and os.path.isfile(ps[0]) else "")
        elif self.mode == "dir":
            self.name.setText(ps[0] if ps and os.path.isdir(ps[0]) else self.cwd())

    def _clicked(self, idx):
        p = self.model.filePath(idx)
        if self.mode == "save" and os.path.isfile(p):
            self.name.setText(os.path.basename(p))

    def _double(self, idx):
        p = self.model.filePath(idx)
        if os.path.isdir(p):
            self.navigate(p)
        elif self.mode in ("files", "file"):
            self._selected = [p]
            self.accept()
        elif self.mode == "save":
            self.name.setText(os.path.basename(p))

    def selectFile(self, name):
        if self.mode == "save":
            self.name.setText(os.path.basename(name))

    def selectedFiles(self):
        return list(self._selected)

    def _confirm(self):
        if self.mode == "save":
            n = self.name.text().strip()
            if not n:
                return
            p = os.path.join(self.cwd(), os.path.basename(n))
            if os.path.isdir(p):
                self.navigate(p)
                return
            if os.path.exists(p) and not LmMessage.ask(self, "file exists", "%s already exists in this folder.\nReplace it?" % os.path.basename(p), "replace", "cancel"):
                return
            self._selected = [p]
        elif self.mode in ("files", "file"):
            ps = self._paths()
            fs = [p for p in ps if os.path.isfile(p)]
            if not fs:
                if ps and os.path.isdir(ps[0]):
                    self.navigate(ps[0])
                return
            self._selected = fs if self.mode == "files" else fs[:1]
        else:
            ps = self._paths()
            self._selected = [ps[0] if ps and os.path.isdir(ps[0]) else self.cwd()]
        self.accept()
