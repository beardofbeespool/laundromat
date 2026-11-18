"""Dev tool: render the app's Qt windows in a theme and save PNGs (offscreen). Usage: qt_dialog_shot.py THEME OUTDIR"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
import qt_theme
from qt_widgets import LmMessage
theme, out = sys.argv[1], sys.argv[2]
app = QApplication(sys.argv)
app.setStyleSheet(qt_theme.set_theme(theme))
d = tempfile.mkdtemp()
for n in ("Photos", "Photos-cleaned", "trip", "invoices", "Pictures", "Downloads"):
    os.makedirs(os.path.join(d, n))
for n, body in (("IMG_0001.jpg", b"x" * 4_800_000), ("IMG_0002.jpg", b"x" * 5_100_000), ("notes.txt", b"hi"), ("export-2026.zip", b"x" * 28_000_000), ("report.pdf", b"x" * 90_000)):
    open(os.path.join(d, n), "wb").write(body)
dlg = qt_theme.styled_filedialog(None, "save cleaned file", d, "save")
dlg.selectFile("IMG_0001.clean.jpg")
dlg.show()
dd = qt_theme.styled_filedialog(None, "choose where to save the cleaned files", d, "dir")
dd.show()
op = qt_theme.styled_filedialog(None, "choose photos", d, "files", ["Photos (*.jpg *.jpeg *.png *.webp)", "All files (*)"])
op.show()
msg = LmMessage(None, "the engine was not found", "The pii-guard engine was not found at ~/.claude/pii-guard.\nInstall it there or set LAUNDROMAT_ENGINE_DIR.", "warning")
msg.show()
ask = LmMessage(None, "file exists", "IMG_0001.clean.jpg already exists in this folder.\nReplace it?", "question", "replace", "cancel")
ask.show()
def shoot():
    os.makedirs(out, exist_ok=True)
    # show the hover state on one action button, the way a mouse over it would
    op.b_newf._hover = True; op.b_newf.update(); dlg.view.selectAll(); op.view.selectAll()
    app.processEvents()
    r = [w.grab().save(os.path.join(out, "%s_%s.png" % (n, theme))) for n, w in (("lm_save", dlg), ("lm_dir", dd), ("lm_open", op), ("lm_msg", msg), ("lm_ask", ask))]
    print(theme, "saved:", all(r))
    app.quit()
QTimer.singleShot(2500, shoot)
app.exec()
