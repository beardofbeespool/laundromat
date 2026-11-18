"""Dev tool: render the app's Qt dialogs in a theme and save PNGs (offscreen). Usage: qt_dialog_shot.py THEME OUTDIR"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox
import qt_theme
theme, out = sys.argv[1], sys.argv[2]
app = QApplication(sys.argv)
app.setStyleSheet(qt_theme.qss(theme))
d = tempfile.mkdtemp()
for n in ("Photos", "Photos-cleaned", "trip", "invoices", "Pictures", "Downloads"):
    os.makedirs(os.path.join(d, n))
for n, body in (("IMG_0001.jpg", b"x" * 4_800_000), ("IMG_0002.jpg", b"x" * 5_100_000), ("notes.txt", b"hi"), ("export-2026.zip", b"x" * 28_000_000)):
    open(os.path.join(d, n), "wb").write(body)
dlg = qt_theme.styled_filedialog(None, "save cleaned file", d, "save")
dlg.selectFile("IMG_0001.clean.jpg")
qt_theme.show_front(dlg)
dd = qt_theme.styled_filedialog(None, "choose where to save the cleaned files", d, "dir")
qt_theme.show_front(dd)
box = QMessageBox(QMessageBox.Icon.Warning, qt_theme.title("the engine was not found"), "The pii-guard engine was not found at ~/.claude/pii-guard.\nInstall it there or set LAUNDROMAT_ENGINE_DIR.",
                  QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
box.show()
def shoot():
    os.makedirs(out, exist_ok=True)
    print(theme, "save:", dlg.grab().save(os.path.join(out, "dlg_save_%s.png" % theme)),
          "| folder:", dd.grab().save(os.path.join(out, "dlg_dir_%s.png" % theme)),
          "| message:", box.grab().save(os.path.join(out, "dlg_msg_%s.png" % theme)))
    app.quit()
QTimer.singleShot(1500, shoot)
app.exec()
