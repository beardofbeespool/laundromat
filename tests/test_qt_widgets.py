"""Tests for the app's own Qt windows (picker, messages). Needs PyQt6; run offscreen:
   QT_QPA_PLATFORM=offscreen python3 -I tests/test_qt_widgets.py        (the build runs it with the AppDir's Python)"""
import os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtCore import QPoint, QFileInfo
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication, QFileIconProvider
import qt_theme
import qt_widgets as W
app = QApplication(sys.argv)
FAILED = False
def check(c, m):
    global FAILED
    print(("ok   " if c else "FAIL ") + m)
    if not c: FAILED = True
def wait_for(cond, ms=8000):
    t = time.time()
    while time.time() - t < ms / 1000:
        app.processEvents(); time.sleep(0.02)
        if cond(): return True
    return False
def rows(dlg): return dlg.model.rowCount(dlg.model.index(dlg.cwd()))
def px(img, x, y): return QColor(img.pixel(x, y))
def near(a, b, tol=14): return abs(a.red() - b.red()) <= tol and abs(a.green() - b.green()) <= tol and abs(a.blue() - b.blue()) <= tol

# ---- pure helpers
check(W.parse_filters(["Photos (*.jpg *.png)", "All files (*)"]) == [("Photos", ["*.jpg", "*.png"]), ("All files", ["*"])], "filters like 'Photos (*.jpg *.png)' are parsed")
check(W.parse_filters(None) == [("All files", ["*"])], "no filters -> all files")
check(any(l == "home" for l, _ in W.places()) and any(p == "/" for _, p in W.places()), "places list has home and the root")
check(W.human_size(0) == "0 B" and W.human_size(1536) == "1.5 KB" and W.human_size(5 * 1024 * 1024) == "5.0 MB", "human sizes")

t = tempfile.mkdtemp()
for n in ("Photos", "trip", ".hiddendir"): os.makedirs(os.path.join(t, n))
for n, b in (("a.jpg", b"x"), ("b.png", b"x"), ("notes.txt", b"x"), (".secret.jpg", b"x")): open(os.path.join(t, n), "wb").write(b)
for theme in ("kvm", "navy", "phosphor", "amber"):
    app.setStyleSheet(qt_theme.set_theme(theme))
    P = qt_theme.PALETTES[theme]
    dlg = W.LmFileDialog(None, "choose photos", t, "files", ["Photos (*.jpg *.png)", "All files (*)"])
    dlg.show(); app.processEvents()
    wait_for(lambda: rows(dlg) >= 4)
    img = dlg.grab().toImage()
    # --- every panel is outlined in ITS OWN colour (sampled from real rendered pixels on the top border line)
    got = {}
    for name, panel, key in (("places", dlg.places_panel, "dirty"), ("files", dlg.files_panel, "clean"), ("actions", dlg.act_panel, "act"), ("name", dlg.name_panel, "win")):
        o = panel.mapTo(dlg, QPoint(0, 0)); x = o.x() + panel.width() // 2; y = o.y() + 9
        got[name] = (px(img, x, y), QColor(P["panels"][key]))
    bad = [n for n, (a, b) in got.items() if not near(a, b)]
    check(not bad, "[%s] each panel's border is drawn in its own theme colour%s" % (theme, (" - wrong: %s" % bad) if bad else ""))
    if theme == "kvm":
        check(len({c.name() for _, c in got.values()}) == 4 and len({a.name() for a, _ in got.values()}) >= 4, "[kvm] the four panel outlines are four different colours (multi-colour outlines)")
    # --- hover: painted solid selection colour, text in the dark selection-text colour (cannot vanish)
    b = dlg.b_newf; o = b.mapTo(dlg, QPoint(0, 0)); bw, bh = b.width(), b.height()
    b._hover = False; b.update(); app.processEvents(); off = dlg.grab().toImage()
    b._hover = True; b.update(); app.processEvents(); on = dlg.grab().toImage()
    check(near(px(off, o.x() + 2, o.y() + bh // 2), QColor(P["bg"]), 6), "[%s] idle action button sits on the normal background" % theme)
    check(near(px(on, o.x() + 2, o.y() + bh // 2), QColor(P["sel"]), 6), "[%s] hovered action button is filled with the selection colour" % theme)
    n_text = sum(1 for xx in range(8, bw - 8) for yy in range(4, bh - 4) if near(px(on, o.x() + xx, o.y() + yy), QColor(P["selfg"]), 40))
    n_bg = sum(1 for xx in range(8, bw - 8) for yy in range(4, bh - 4) if near(px(on, o.x() + xx, o.y() + yy), QColor(P["sel"]), 6))
    b._hover = False
    check(n_text > 40 and n_bg > 400, "[%s] hovered text is drawn (%d dark-text pixels on %d selection-colour pixels)" % (theme, n_text, n_bg))
    # --- icons: drawn strokes with real contrast, plus a distinct dark variant for selected rows
    ic = W.ThemedIcons()
    for kind in ("folder", "file", "image", "archive", "drive"):
        pm = ic._pix(kind).toImage(); lit = [QColor(pm.pixelColor(xx, yy)) for xx in range(18) for yy in range(18) if QColor(pm.pixelColor(xx, yy)).alpha() > 120]
        lm = lambda c: 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()
        bright = sum(1 for c in lit if lm(c) - lm(QColor(P["bg"])) > 0.25)
        check(len(lit) >= 14 and bright >= 0.6 * len(lit), "[%s] %s icon: %d stroke pixels, %d clearly brighter than the background" % (theme, kind, len(lit), bright)) if theme in ("kvm", "navy") else None
        sm = ic._pix(kind, QColor(P["selfg"])).toImage()
        dark = sum(1 for xx in range(18) for yy in range(18) if QColor(sm.pixelColor(xx, yy)).alpha() > 120 and lm(QColor(sm.pixelColor(xx, yy))) < 0.2)
        check(dark >= 14, "[%s] %s icon has a dark variant for selected rows (%d px)" % (theme, kind, dark)) if theme == "kvm" else None
    app.processEvents()
    dlg.reject()

# ---- behaviour (kvm)
app.setStyleSheet(qt_theme.set_theme("kvm"))
d = W.LmFileDialog(None, "choose photos", t, "files", ["Photos (*.jpg *.png)", "All files (*)"]); d.show(); wait_for(lambda: rows(d) >= 3)
names = sorted(d.model.fileName(d.model.index(i, 0, d.model.index(t))) for i in range(rows(d)))
check(names == ["Photos", "a.jpg", "b.png", "trip"], "the 'Photos' filter hides non-photos but keeps folders, and hides dotfiles (%s)" % names)
d.filter_box.setCurrentIndex(1); wait_for(lambda: rows(d) >= 4)
check("notes.txt" in {d.model.fileName(d.model.index(i, 0, d.model.index(t))) for i in range(rows(d))}, "switching to 'All files' shows everything")
d.toggle_hidden(); wait_for(lambda: rows(d) >= 7)
check(".secret.jpg" in {d.model.fileName(d.model.index(i, 0, d.model.index(t))) for i in range(rows(d))} and d.b_hid.label == "hide hidden files", "the hidden-files action shows dotfiles")
d.view.selectAll(); d._confirm()
sel = d.selectedFiles()
check(d.result() == 1 and all(os.path.isfile(p) for p in sel) and len(sel) >= 3, "open (multi): selecting everything returns FILES only (%d), never folders" % len(sel))
d2 = W.LmFileDialog(None, "choose a folder", t, "dir"); d2.show(); wait_for(lambda: rows(d2) >= 2)
d2._confirm()
check(d2.selectedFiles() == [t], "choose-folder with nothing selected returns the folder you are in")
d3 = W.LmFileDialog(None, "choose a folder", t, "dir"); d3.show(); wait_for(lambda: rows(d3) >= 2)
d3.navigate(os.path.join(t, "Photos")); d3.go_back(); d3.go_forward()
check(d3.cwd() == os.path.join(t, "Photos") and d3.b_back.isEnabled(), "back / forward history works")
d3.go_up(); check(d3.cwd() == t, "up one level works")
p = d3.create_folder("Photos-cleaned")
check(p == os.path.join(t, "Photos-cleaned") and os.path.isdir(p) and d3.cwd() == p and d3._selected == [] , "new folder is created and entered")
check(d3.create_folder("../../evil") == os.path.join(p, "evil") and os.path.isdir(os.path.join(p, "evil")), "a '../' folder name cannot escape the current folder")
d3._confirm(); check(d3.selectedFiles() == [os.path.join(p, "evil")], "choose-folder returns the folder you created and entered")
s = W.LmFileDialog(None, "save cleaned file", t, "save"); s.show(); wait_for(lambda: rows(s) >= 2)
s.selectFile("a.jpg")
W.LmMessage.auto_answer = False; s._confirm()
check(s.result() != 1 and s.selectedFiles() == [], "save: an existing file asks before replacing; answering no keeps the dialog open")
W.LmMessage.auto_answer = True; s._confirm()
check(s.result() == 1 and s.selectedFiles() == [os.path.join(t, "a.jpg")], "save: answering yes accepts")
W.LmMessage.auto_answer = None
s2 = W.LmFileDialog(None, "save cleaned file", t, "save"); s2.show(); s2.selectFile("../../new.clean.jpg"); s2._confirm()
check(s2.selectedFiles() == [os.path.join(t, "new.clean.jpg")], "save: a typed '../' name stays in the current folder")
W.LmMessage.auto_answer = True; check(W.LmMessage.ask(None, "x", "y") is True, "message boxes: ask() can be answered by tests"); W.LmMessage.auto_answer = None
check(os.path.isfile(os.path.join(t, "a.jpg")), "nothing was changed on disk by browsing")
print("\nRESULT:", "FAILURES" if FAILED else "all passed"); sys.exit(1 if FAILED else 0)
