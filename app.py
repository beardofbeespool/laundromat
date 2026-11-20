#!/usr/bin/env python3
"""Laundromat native window. The same UI as the web version, in-process.

* No HTTP server, no listening port: the page talks to api.py through a QWebChannel bridge.
* No network: a request interceptor blocks everything except data:/blob:/about:/qrc:.
* Engine: loaded from ~/.claude/pii-guard (shared with pii-cleanse and the hooks); not bundled.
Run:  python3 app.py            (needs PyQt6 + PyQt6-WebEngine)
      python3 app.py --selftest [--shot out.png]   headless check (use QT_QPA_PLATFORM=offscreen)
"""
import json
import os
import re
import sys
import threading
import time

_T0 = time.time()
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TRACE = bool(os.environ.get("LAUNDROMAT_TRACE")) or "--selftest" in sys.argv


def trace(msg):  # LAUNDROMAT_TRACE=1 prints a startup timeline to stderr (no user data)
    if TRACE:
        print("[trace +%.2fs] %s" % (time.time() - _T0, msg), file=sys.stderr, flush=True)

SELFTEST = "--selftest" in sys.argv
if SELFTEST:
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --no-sandbox")
if os.environ.get("APPIMAGE") or os.environ.get("LAUNDROMAT_NO_SANDBOX"):
    # An AppImage can't carry a setuid chrome-sandbox. Acceptable here: the window only ever shows
    # its own page, and every network request is blocked below.
    os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")

import api  # noqa: E402
import core  # noqa: E402
import outdir  # noqa: E402
import qt_theme  # noqa: E402
from qt_widgets import LmMessage  # noqa: E402
core.TRACE_HOOK = trace
trace('python modules imported (core, api)')
from PyQt6.QtCore import (QEvent, QFile, QIODevice, QObject, QStandardPaths, Qt, QTimer, QUrl,  # noqa: E402
                          pyqtSignal, pyqtSlot, QCoreApplication)
from PyQt6.QtGui import QColor, QDesktopServices  # noqa: E402
from PyQt6.QtWebChannel import QWebChannel  # noqa: E402
from PyQt6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineScript,  # noqa: E402
                                   QWebEngineSettings, QWebEngineUrlRequestInterceptor)
from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget  # noqa: E402

BASE_URL = "https://laundromat.invalid/"  # valid origin for localStorage/clipboard; never actually fetched
ALLOWED_SCHEMES = {"data", "blob", "about", "qrc"}


SOURCE_PATHS = []          # real paths of what the user last dropped/picked (the page itself cannot see them)
OUT = {"dir": None}        # the folder batch results are written to
_VIEW = [None]
LAST_DIR = [None]          # where the last picker was, so the next one starts there
GUI = None


class GuiCall(QObject):
    """Run a function on the GUI thread from a worker thread and wait for its result (dialogs must live on the GUI thread)."""
    call = pyqtSignal(object, object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._run)

    @pyqtSlot(object, object)
    def _run(self, fn, box):
        try:
            box["r"] = fn()
        except Exception as e:  # noqa: BLE001
            box["e"] = e
        finally:
            box["ev"].set()


def run_on_gui(fn, timeout=3600):
    box = {"ev": threading.Event()}
    GUI.call.emit(fn, box)
    box["ev"].wait(timeout)
    if "e" in box:
        raise box["e"]
    return box.get("r")


SOURCE_DIRS = {}           # original file name stem (lower case) -> the folder it came from; every file the user dropped or picked
SOURCE_ROOTS = []          # dropped/picked FOLDERS, newest first (their files are found by a bounded walk)


def _stem(name):
    return os.path.splitext(os.path.basename(name))[0].lower()


def _record_sources(paths):
    ps = [p for p in paths if p]
    if ps:
        SOURCE_PATHS[:] = ps
    for p in ps:
        if os.path.isfile(p):
            SOURCE_DIRS[_stem(p)] = os.path.dirname(p)
        elif os.path.isdir(p):
            if p in SOURCE_ROOTS:
                SOURCE_ROOTS.remove(p)
            SOURCE_ROOTS.insert(0, p)
            del SOURCE_ROOTS[10:]


def save_start_dir(download_name):
    """Where the save dialog opens: the folder of the ORIGINAL file this download was made from (photo.clean.jpg <- photo.png), else the
    folder of the last thing dropped/picked, else the last folder used, else Downloads."""
    m = re.match(r"^(.*?)\.clean(\.[^./]*)?$", os.path.basename(download_name), re.I)
    stem = (m.group(1) if m else os.path.splitext(os.path.basename(download_name))[0]).lower()
    if stem in SOURCE_DIRS and os.path.isdir(SOURCE_DIRS[stem]):
        return SOURCE_DIRS[stem]
    seen = 0
    for root in SOURCE_ROOTS:
        for d, dirs, files in os.walk(root):
            for f in files:
                seen += 1
                if _stem(f) == stem:
                    return d
            if seen > 20000:
                break
    if SOURCE_PATHS:
        p = SOURCE_PATHS[0]
        return p if os.path.isdir(p) else os.path.dirname(p)
    return LAST_DIR[0]


def choose_folder_dialog(start):
    if SELFTEST:
        return os.path.join(os.environ.get("HOME", "/tmp"), "selftest-picked")
    dlg = qt_theme.styled_filedialog(_VIEW[0], "choose where to save the cleaned files (the new-folder button makes one)", start, "dir")
    qt_theme.show_front(dlg)
    return dlg.selectedFiles()[0] if dlg.exec() else None


def native_route(route, p):
    if route == "/native/theme":
        name = str(p.get("theme", "kvm"))
        if name in qt_theme.PALETTES:
            run_on_gui(lambda: QApplication.instance().setStyleSheet(qt_theme.set_theme(name)))   # every Qt window opened from now on matches the page
        return {"ok": True}
    if route == "/native/sources":
        return {"paths": list(SOURCE_PATHS)}
    if route == "/native/output_default":
        OUT["dir"] = outdir.default_output_dir(SOURCE_PATHS)
        return {"dir": OUT["dir"], "known": bool(SOURCE_PATHS)}
    if route == "/native/choose_folder":
        d = run_on_gui(lambda: choose_folder_dialog(OUT["dir"]))
        if d:
            OUT["dir"] = d
        return {"dir": OUT["dir"], "chosen": bool(d)}
    if route == "/native/save_file":
        try:
            return {"path": outdir.write_file(OUT["dir"], p.get("name", "file"), p.get("b64", ""))}
        except (ValueError, OSError) as e:
            raise core.UserError("Could not save: %s" % e)
    if route == "/native/open_folder":
        if not SELFTEST and OUT["dir"]:
            run_on_gui(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(OUT["dir"])))
        return {"ok": True}
    if SELFTEST and route == "/native/_test_sources":
        SOURCE_PATHS[:] = p.get("paths", [])
        return {"ok": True}
    raise core.UserError("Unknown native route.")


class DropSpy(QObject):
    """Notes the real paths of dropped files WITHOUT consuming the event: the page still receives its normal drop."""

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Type.ChildAdded:
            c = ev.child()
            if c is not None and c.isWidgetType():
                c.installEventFilter(self)
        elif t == QEvent.Type.Drop:
            try:
                _record_sources([u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()])
            except Exception:  # noqa: BLE001
                pass
        return False


_FIRST_CALL = []
BATCH = {"on": False, "dir": None}   # multi-file saves: ask for a folder once, then save the rest there


def unique_path(folder, name):
    base, ext = os.path.splitext(name)
    p, n = os.path.join(folder, name), 1
    while os.path.exists(p):
        p = os.path.join(folder, "%s (%d)%s" % (base, n, ext))
        n += 1
    return p


class Bridge(QObject):
    """JS -> Python. Work runs on a thread so OCR never freezes the window."""
    result = pyqtSignal(str, str)

    @pyqtSlot(str, str, str)
    def call(self, cid, route, payload):
        threading.Thread(target=self._run, args=(cid, route, payload), daemon=True).start()

    def _run(self, cid, route, payload):
        t0 = time.time()
        try:
            if route == "/native/batch":
                BATCH["on"] = bool(json.loads(payload or "{}").get("on"))
                BATCH["dir"] = None
                out = {"ok": True}
            elif route.startswith("/native/"):
                out = native_route(route, json.loads(payload or "{}"))
            elif route == "/api/status":
                if not _FIRST_CALL:
                    _FIRST_CALL.append(1)
                    trace("page is up (first bridge call from the UI)")
                out = api.status("native")
            else:
                out = api.handle(route, json.loads(payload or "{}"))
        except core.UserError as e:
            out = {"error": str(e)}
        except Exception as e:  # never leak content in errors
            out = {"error": "Internal error (%s). Nothing was returned." % type(e).__name__}
        try:
            payload_out = api.dumps(out)
        except Exception as e:  # ALWAYS reply, or the page would wait forever
            out = {"error": "Internal error (%s) encoding the result. Nothing was returned." % type(e).__name__}
            payload_out = json.dumps(out)
        if SELFTEST and route != "/api/preview":
            print("[bridge] %s %.1fs %s (%d bytes)" % (route, time.time() - t0, "ERROR" if "error" in out else "ok", len(payload_out)),
                  file=sys.stderr, flush=True)
        self.result.emit(cid, payload_out)


class NoNetwork(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        if info.requestUrl().scheme() not in ALLOWED_SCHEMES:
            info.block(True)


class Page(QWebEnginePage):
    def __init__(self, profile, parent, window):
        super().__init__(profile, parent)
        self.win = window

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        return nav_type != QWebEnginePage.NavigationType.NavigationTypeLinkClicked  # no link-outs; network is blocked anyway

    def chooseFiles(self, mode, old, accepted):
        FS = QWebEnginePage.FileSelectionMode
        if SELFTEST or mode == FS.FileSelectSave or os.environ.get("LAUNDROMAT_SYSTEM_PICKER") == "1":
            res = list(super().chooseFiles(mode, old, accepted)) if not SELFTEST else []   # the system picker, only if asked for
        else:
            if mode == FS.FileSelectUploadFolder:
                dlg = qt_theme.styled_filedialog(self.win, "choose a folder of photos", LAST_DIR[0], "dir")
            else:
                photos = any("image" in a for a in accepted)
                filters = (["Photos (*.jpg *.jpeg *.jpe *.png *.webp *.tif *.tiff *.gif *.bmp *.heic *.heif *.avif)", "All files (*)"]
                           if photos else ["All files (*)"])
                dlg = qt_theme.styled_filedialog(self.win, "choose photos" if photos else "open files", LAST_DIR[0],
                                                 "files" if mode == FS.FileSelectOpenMultiple else "file", filters)
            qt_theme.show_front(dlg)
            res = dlg.selectedFiles() if dlg.exec() else []
        if res:
            LAST_DIR[0] = res[0] if os.path.isdir(res[0]) else os.path.dirname(res[0])
        _record_sources(list(res))
        return res

    def createWindow(self, _type):
        return None

    def javaScriptConfirm(self, origin, msg):
        return LmMessage.ask(self.win, "laundromat", msg)

    def javaScriptAlert(self, origin, msg):
        LmMessage.info(self.win, "laundromat", msg)

    def javaScriptConsoleMessage(self, level, message, line, source):
        if SELFTEST:
            print("[js]", message, file=sys.stderr)


def inject_script():
    f = QFile(":/qtwebchannel/qwebchannel.js")
    f.open(QIODevice.OpenModeFlag.ReadOnly)
    src = bytes(f.readAll()).decode("utf-8")
    f.close()
    src += """
window.__NATIVE__=true;
window.__bridgePromise=new Promise(function(res){new QWebChannel(qt.webChannelTransport,function(ch){
  var b=ch.objects.bridge;b.result.connect(function(id,j){window.__onResult(id,j)});res(b)})});
"""
    s = QWebEngineScript()
    s.setName("laundromat-bridge")
    s.setSourceCode(src)
    s.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    s.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    s.setRunsOnSubFrames(False)
    return s


def main():
    try:  # point QtWebEngine at its locale data explicitly (a missing en-US.pak made Chromium print pages of warnings)
        import PyQt6 as _pq
        _loc = os.path.join(os.path.dirname(_pq.__file__), "Qt6", "translations", "qtwebengine_locales")
        if os.path.isdir(_loc):
            os.environ.setdefault("QTWEBENGINE_LOCALES_PATH", _loc)
    except Exception:
        pass
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    global GUI
    app.setApplicationName("Laundromat")
    GUI = GuiCall()
    app.setStyleSheet(qt_theme.set_theme("kvm"))
    app.setDesktopFileName("laundromat")
    trace("QApplication created")
    try:
        if core.engine is None:
            raise core.UserError("The pii-guard engine was not found at %s.\nInstall it there or set LAUNDROMAT_ENGINE_DIR."
                                 % core.ENGINE_DIR.replace(os.path.expanduser("~"), "~"))
        # the self-test now runs in the background (core.warmup) so the window is not delayed; washing waits for it
    except core.UserError as e:
        if SELFTEST:
            print("SELFTEST FAIL:", e)
            return 2
        LmMessage.error(None, "laundromat", str(e))
        return 2

    data_dir = os.path.join(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation), "laundromat")
    os.makedirs(os.path.join(data_dir, "storage"), exist_ok=True)
    profile = QWebEngineProfile("laundromat")
    profile.setPersistentStoragePath(os.path.join(data_dir, "storage"))  # theme + sync prefs only
    profile.setCachePath(os.path.join(data_dir, "cache"))
    profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.NoCache)
    profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
    interceptor = NoNetwork()
    profile.setUrlRequestInterceptor(interceptor)

    view = QWebEngineView()
    page = Page(profile, view, view)
    view.setPage(page)
    _VIEW[0] = view
    spy = DropSpy(view)
    view.installEventFilter(spy)
    for _c in view.findChildren(QWidget):
        _c.installEventFilter(spy)
    page.loadFinished.connect(lambda ok: view.focusProxy() and view.focusProxy().installEventFilter(spy))
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, True)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanPaste, True)
    page.scripts().insert(inject_script())

    bridge = Bridge()
    channel = QWebChannel(page)
    channel.registerObject("bridge", bridge)
    page.setWebChannel(channel, QWebEngineScript.ScriptWorldId.MainWorld)

    SAVES = []

    def handle_download(d):
        name = d.downloadFileName()
        if SELFTEST:  # no dialog in the headless test: save to a folder like the dialog/batch logic would, and record it
            folder = os.path.join(os.environ.get("HOME", "/tmp"), "selftest-saves")
            os.makedirs(folder, exist_ok=True)
            if BATCH["on"] and not BATCH["dir"]:
                BATCH["dir"] = folder
            path = unique_path(folder, name)
            d.setDownloadDirectory(os.path.dirname(path))
            d.setDownloadFileName(os.path.basename(path))
            d.accept()
            SAVES.append(path)
            return
        if BATCH["on"] and BATCH["dir"]:
            path = unique_path(BATCH["dir"], name)
        else:
            # Qt's own (non-native) dialog, themed like the page and always above the app window. The system portal dialog used before
            # could open BEHIND the app window, so saving looked like it did nothing.
            dlg = qt_theme.styled_filedialog(view, "save cleaned file", BATCH["dir"] or save_start_dir(name) or QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.DownloadLocation), "save")
            dlg.selectFile(name)
            qt_theme.show_front(dlg)
            if not dlg.exec():
                d.cancel()
                return
            path = dlg.selectedFiles()[0]
            if BATCH["on"]:
                BATCH["dir"] = os.path.dirname(path)
        d.setDownloadDirectory(os.path.dirname(path))
        d.setDownloadFileName(os.path.basename(path))
        d.accept()
    DL = {"queue": [], "busy": False}

    def on_download(d):
        # Several downloads used to arrive while the first save dialog was open (its nested event loop delivered them), and each opened
        # ITS OWN dialog. Queue them and handle one at a time.
        DL["queue"].append(d)
        if DL["busy"]:
            return
        DL["busy"] = True
        try:
            while DL["queue"]:
                handle_download(DL["queue"].pop(0))
        finally:
            DL["busy"] = False
    profile.downloadRequested.connect(on_download)

    with open(os.path.join(HERE, "laundromat.html"), "rb") as fh:
        html = fh.read().decode("utf-8").replace("__VERSION__", api.VERSION)
    view.setWindowTitle("Laundromat")
    view.resize(1500, 920)
    page.setBackgroundColor(QColor("#000000"))   # dark from the first frame, never a white flash
    view.setStyleSheet("background:#000000")
    page.loadFinished.connect(lambda ok: trace("page loaded (ok=%s)" % ok))
    page.loadStarted.connect(lambda: trace("page load started"))
    page.renderProcessPidChanged.connect(lambda pid: trace("browser engine renderer process started"))
    page.setHtml(html, QUrl(BASE_URL))
    view.show()
    trace("window shown")
    core.warmup()   # self-test, OCR canary and face model, in the background

    ready_timer = QTimer()

    def poll_ready():
        if not core.READY.is_set():
            return
        ready_timer.stop()
        if core.READY_ERR:
            if SELFTEST:
                print("SELFTEST FAIL:", core.READY_ERR)
                app.exit(2)
            else:
                LmMessage.error(view, "laundromat", core.READY_ERR)
                app.exit(2)
    ready_timer.timeout.connect(poll_ready)
    ready_timer.start(150)

    if SELFTEST:
        arg = lambda name: sys.argv[sys.argv.index(name) + 1] if name in sys.argv else None
        shot, editor_img, editor_shot = arg("--shot"), arg("--editor-image"), arg("--editor-shot")
        strip_img, strip_shot = arg("--strip-image"), arg("--strip-shot")
        batch_dir, batch_shot = arg("--batch-dir"), arg("--batch-shot")
        archive_zip, archive_shot = arg("--archive-zip"), arg("--archive-shot")
        expect_faces = int(arg("--expect-faces") or 0)
        state = {"good": True}

        def finish():
            print("SELFTEST", "PASS" if state["good"] else "FAIL")
            app.exit(0 if state["good"] else 1)

        def editor_stage():
            import base64
            b64 = base64.b64encode(open(editor_img, "rb").read()).decode()
            page.runJavaScript("(function(){var b=atob('%s'),u=new Uint8Array(b.length);for(var i=0;i<b.length;i++)u[i]=b.charCodeAt(i);"
                               "handleFiles([new File([u],'fixture.png',{type:'image/png'})],'edit')})()" % b64)

            def check_editor():
                js = ("JSON.stringify({open:document.getElementById('imgdlg').open,kinds:shapes.map(function(s){return s.kind}),"
                      "faces:!!document.querySelector('#st-faces .ok'),zoom:zoom,tools:document.querySelectorAll('.tool').length})")

                def cb(raw):
                    d = json.loads(raw)
                    nf, nt = d["kinds"].count("face"), d["kinds"].count("text")
                    print("editor dialog open:", d["open"], "| text shapes:", nt, "| face shapes:", nf, "| face detector indicator ok:", d["faces"],
                          "| tools:", d["tools"])
                    ok_ = d["open"] and nt + nf > 0 and d["tools"] == 5 and (nf >= expect_faces)
                    if expect_faces:
                        ok_ = ok_ and d["faces"]
                    print("editor stage:", "ok" if ok_ else "NO")
                    if editor_shot:
                        print("editor screenshot:", "saved" if view.grab().save(editor_shot) else "FAILED")
                    state["good"] = state["good"] and ok_
                    design_stage(finish, True)
                page.runJavaScript(js, cb)
            QTimer.singleShot(15000, check_editor)

        def archive_stage(next_stage):
            """The user's real case: drop a photo-library .zip. The page opens it, strips the photos, writes <name>.clean.zip."""
            import base64
            import zipfile
            import strip as _strip
            with open(archive_zip, "rb") as fh:
                b64 = base64.b64encode(fh.read()).decode()
            page.runJavaScript("(function(){var b=atob('%s'),u=new Uint8Array(b.length);for(var i=0;i<b.length;i++)u[i]=b.charCodeAt(i);"
                               "handleFiles([new File([u],'immich-fake.zip',{type:'application/zip'})])})()" % b64)
            res = {}

            def after_run():
                zips = [s for s in SAVES if s.endswith("immich-fake.clean.zip")]
                ok_ = True
                d1 = res.get("open", {})
                print("archive dropped: strip dialog opened with an archive summary:", "yes" if d1.get("open") and d1.get("arc") == "flex" and "6 photos" in d1.get("text", "") else "NO",
                      "|", d1.get("text", "").replace("\n", " ")[:150])
                ok_ = ok_ and d1.get("open") and d1.get("arc") == "flex" and "6 photos" in d1.get("text", "") and "NOT be in the output" in d1.get("text", "")
                d2 = res.get("done", {})
                print("archive result: %s" % d2.get("sum", "").replace("\n", " ")[:170])
                try:
                    z = zipfile.ZipFile(zips[0])
                    names = z.namelist()
                    clean = all(not _strip.inspect(z.read(n))["found"] for n in names)
                    arc_ok = z.testzip() is None and len(names) == 6 and all(n.startswith("library/2015/") and ".clean." in n for n in names) and clean and \
                        not any(n.endswith((".json", ".mp4", ".heic")) or "MACOSX" in n for n in names)
                    print("archive output on disk: %d photos, CRC ok, folders kept, all clean, sidecar/video/heic/junk left out: %s" % (len(names), "yes" if arc_ok else "NO"))
                except Exception as e:
                    arc_ok = False
                    print("archive output on disk: NO (%s)" % type(e).__name__)
                ok_ = ok_ and arc_ok and "NOT in the output" in d2.get("sum", "")
                if archive_shot:
                    print("archive screenshot:", "saved" if view.grab().save(archive_shot) else "FAILED")
                state["good"] = state["good"] and ok_
                page.runJavaScript("document.getElementById('sp-done').click();0")
                QTimer.singleShot(400, next_stage)

            def run_it():
                page.runJavaScript("document.querySelector('input[name=sout][value=zip]').click();document.getElementById('strip-go').click();0")
                QTimer.singleShot(9000, lambda: page.runJavaScript(
                    "JSON.stringify({sum:document.getElementById('spsum').innerText,done:!document.getElementById('sp-done').hidden})",
                    lambda raw: (res.__setitem__("done", json.loads(raw)), after_run())))

            def probe_open():
                page.runJavaScript("JSON.stringify({open:document.getElementById('stripdlg').open,arc:document.getElementById('striparc').style.display,"
                                   "text:document.getElementById('striparctext').innerText,count:document.getElementById('stripcount').innerText})",
                                   lambda raw: (res.__setitem__("open", json.loads(raw)), run_it()))
            QTimer.singleShot(5000, probe_open)

        def batch_stage(next_stage):
            """Drop a folder of photos through the real page: strip to ONE ZIP, then to individual files; verify what landed on disk."""
            import base64
            import zipfile
            import strip as _strip
            names = sorted(os.listdir(batch_dir))
            js_files = []
            for n in names:
                with open(os.path.join(batch_dir, n), "rb") as fh:
                    js_files.append("['%s','%s','%s']" % (n, "image/png" if n.endswith(".png") else "image/jpeg", base64.b64encode(fh.read()).decode()))
            page.runJavaScript("(function(){var L=[%s].map(function(t){var b=atob(t[2]),u=new Uint8Array(b.length);for(var i=0;i<b.length;i++)u[i]=b.charCodeAt(i);"
                               "var f=new File([u],t[0],{type:t[1]});f.__path='holiday/'+t[0];return f});window.__bf=L;openStrip(L)})()" % ",".join(js_files))
            res = {}

            def run_mode(mode, then):
                page.runJavaScript("document.querySelector('input[name=sout][value=%s]').checked=true;document.getElementById('strip-go').click();0" % mode)

                def probe():
                    page.runJavaScript("JSON.stringify({sum:document.getElementById('spsum').innerText,rows:document.querySelectorAll('#splist div').length,"
                                       "done:!document.getElementById('sp-done').hidden,fill:document.getElementById('spbar').innerText})",
                                       lambda raw: (res.__setitem__(mode, json.loads(raw)), then()))
                QTimer.singleShot(9000, probe)

            def finish_batch():
                import glob
                zips = [s for s in SAVES if s.endswith(".zip")]
                picked = os.path.join(os.environ.get("HOME", "/tmp"), "selftest-picked")
                files = sorted(glob.glob(os.path.join(picked, "**", "*.clean.*"), recursive=True))
                ok_ = True
                zr = res.get("zip", {})
                print("batch (zip): summary shown:", "yes" if "stripped" in zr.get("sum", "") and zr.get("done") is True and "100%" in zr.get("fill", "") else "NO",
                      "| rows:", zr.get("rows"), "|", zr.get("sum", "").replace("\n", " ")[:110])
                ok_ = ok_ and "stripped" in zr.get("sum", "") and zr.get("done") is True
                try:
                    z = zipfile.ZipFile(zips[0])
                    bad = z.testzip()
                    inner = z.namelist()
                    clean = all(not _strip.inspect(z.read(n))["found"] for n in inner)
                    zip_ok = bad is None and len(inner) == len(names) and all(n.startswith("holiday/") and ".clean." in n for n in inner) and clean
                    print("batch ZIP on disk: %d entries, CRC ok: %s, folder structure kept: %s, every photo verified clean: %s" % (
                        len(inner), bad is None, all(n.startswith("holiday/") for n in inner), clean))
                except Exception as e:
                    zip_ok = False
                    print("batch ZIP on disk: NO (%s)" % type(e).__name__)
                ok_ = ok_ and zip_ok
                files_ok = len(files) == len(names) and all(".clean." in os.path.basename(f) for f in files) and all(not _strip.inspect(open(f, "rb").read())["found"] for f in files)
                no_dialogs = len(zips) == 1 and len([s for s in SAVES if not s.endswith(".zip")]) == 0   # only the ZIP went through the download/save path
                src = os.path.join(os.environ.get("HOME", "/tmp"), "selftest-src", "Photos")
                fr = res.get("folder", {})
                default_ok = fr.get("default") == src + "-cleaned" and fr.get("row") == "block"
                if not default_ok:
                    print("  default folder check: equal=%s, row=%s, same length=%s" % (fr.get("default") == src + "-cleaned", fr.get("row"), len(fr.get("default") or "") == len(src + "-cleaned")))
                change_ok = (fr.get("changed") or "").endswith("selftest-picked")
                print("batch output folder: default is '<source>-cleaned' next to the originals: %s | change button works: %s" % ("yes" if default_ok else "NO (%s)" % fr.get("default"), "yes" if change_ok else "NO"))
                print("batch (folder): %d files written straight into the chosen folder, all verified clean: %s | no save dialogs used: %s" % (
                    len(files), "yes" if files_ok else "NO", "yes" if no_dialogs else "NO"))
                ok_ = ok_ and files_ok and no_dialogs and default_ok and change_ok
                if batch_shot:
                    print("batch screenshot:", "saved" if view.grab().save(batch_shot) else "FAILED")
                state["good"] = state["good"] and ok_
                page.runJavaScript("document.getElementById('sp-done').click();0")
                QTimer.singleShot(400, (lambda: archive_stage(next_stage)) if archive_zip else next_stage)

            def second():
                src = os.path.join(os.environ.get("HOME", "/tmp"), "selftest-src", "Photos")
                os.makedirs(src, exist_ok=True)   # pretend the user dropped this folder: the app records the real path
                page.runJavaScript("document.getElementById('sp-done').click();(async function(){await api('/native/_test_sources',{paths:['%s']});openStrip(window.__bf)})();0" % src)

                def read_default():
                    # the dialog remembers the last "save as" choice (zip, from the first run): pick "folder" like a user would
                    page.runJavaScript("document.querySelector('input[name=sout][value=files]').click();JSON.stringify({default:document.getElementById('outdir').textContent,"
                                       "row:document.getElementById('outrow').style.display})",
                                       lambda raw: (res.__setitem__("folder", json.loads(raw)), click_change()))

                def click_change():
                    page.runJavaScript("document.getElementById('outchange').click();0")

                    def read_changed():
                        page.runJavaScript("document.getElementById('outdir').textContent",
                                           lambda t: (res["folder"].__setitem__("changed", t), run_mode("files", finish_batch)))
                    QTimer.singleShot(1500, read_changed)
                QTimer.singleShot(3500, read_default)

            QTimer.singleShot(3500, lambda: run_mode("zip", second))

        def strip_stage(next_stage):
            """The strip-metadata dialog must open, list what the photo contains, and preselect 'everything' (all 12 categories)."""
            import base64
            b64 = base64.b64encode(open(strip_img, "rb").read()).decode()
            page.runJavaScript("(function(){var b=atob('%s'),u=new Uint8Array(b.length);for(var i=0;i<b.length;i++)u[i]=b.charCodeAt(i);"
                               "openStrip([new File([u],'photo.jpg',{type:'image/jpeg'})])})()" % b64)
            probe = ("JSON.stringify({open:document.getElementById('stripdlg').open,files:document.getElementById('stripfiles').innerText,"
                     "cats:document.querySelectorAll('#scats input').length,checked:document.querySelectorAll('#scats input:checked').length,"
                     "level:document.querySelector('input[name=slevel]:checked').value,keepori:document.getElementById('keepori').checked})")

            def cb3(raw):
                d = json.loads(raw)
                good3 = d["open"] and "GPS location" in d["files"] and d["cats"] == 12 and d["checked"] == 12 and d["level"] == "everything" and d["keepori"]
                print("strip dialog:", "ok" if good3 else "NO", "| opens: %s, categories: %d, preselected: %d, level: %s" % (d["open"], d["cats"], d["checked"], d["level"]))
                print("strip dialog lists the photo's metadata (GPS found):", "yes" if "GPS location" in d["files"] else "NO")
                if strip_shot:
                    print("strip screenshot:", "saved" if view.grab().save(strip_shot) else "FAILED")
                state["good"] = state["good"] and good3
                page.runJavaScript("document.getElementById('stripdlg').close();0")
                QTimer.singleShot(400, (lambda: batch_stage(next_stage)) if batch_dir else next_stage)
            QTimer.singleShot(4500, lambda: page.runJavaScript(probe, cb3))

        DESIGN_JS = r"""(function(){
 function R(e){var r=e.getBoundingClientRect();return {l:r.left,t:r.top,r:r.right,b:r.bottom,w:r.width,h:r.height}}
 var ds=document.querySelectorAll('dialog[open]'),d=ds[ds.length-1];
 if(!d)return JSON.stringify({id:null,vw:innerWidth,vh:innerHeight,problems:['no dialog is open']});
 var vw=innerWidth,vh=innerHeight,out={id:d.id,vw:vw,vh:vh,problems:[]};
 var dlg=d.querySelector('.dlg'),r=R(dlg);
 if(r.l<-0.5||r.t<-0.5||r.r>vw+0.5||r.b>vh+0.5)out.problems.push('dialog is bigger than the window');
 var foot=[].filter.call(d.querySelectorAll('.dlgfoot'),function(f){return f.offsetParent})[0];
 if(!foot)out.problems.push('no visible footer');
 else{var fr=R(foot);if(fr.b>vh+0.5||fr.t<0)out.problems.push('footer is cut off');
   [].forEach.call(foot.querySelectorAll('.act,.btn,select,label'),function(b){if(!b.offsetParent)return;var q=R(b);if(q.b>vh+0.5||q.r>vw+0.5||q.l<-0.5)out.problems.push('footer control cut off: '+(b.id||b.textContent.trim().slice(0,20)))})}
 [].forEach.call(d.querySelectorAll('.panel>.t'),function(t){if(!t.offsetParent)return;var tr=R(t),a=t.parentElement;
   while((a=a.parentElement)&&a!==d){var cs=getComputedStyle(a);if(cs.overflowY!=='visible'||cs.overflowX!=='visible'){var ar=R(a);if(tr.t<ar.t-0.5)out.problems.push('title clipped: '+t.textContent.trim().slice(0,24));break}}});
 out.bodyScrolls=[].some.call(d.querySelectorAll('.dlgbody'),function(b){return b.offsetParent&&b.scrollHeight>b.clientHeight+1});
 if(d.id==='imgdlg'){var cw=document.getElementById('imgwrap'),w=R(cw),c=R(document.getElementById('cv')),pad=20;
   if(Math.abs(r.h-(vh-48))>3)out.problems.push('editor does not fill the window height ('+Math.round(r.h)+' of '+(vh-48)+')');
   if(cw.scrollWidth<=cw.clientWidth+1&&Math.abs((c.l-w.l)-(w.r-c.r))>4)out.problems.push('image is not centered horizontally');
   if(cw.scrollHeight<=cw.clientHeight+1&&Math.abs((c.t-w.t)-(w.b-c.b))>4)out.problems.push('image is not centered vertically');
   var fill=Math.max(c.w/(cw.clientWidth-2*pad),c.h/(cw.clientHeight-2*pad));
   if(fitMode&&zoom<2-1e-6&&fill<0.95)out.problems.push('fit leaves dead space (image fills '+Math.round(fill*100)+'% of the stage)');
   if(fitMode&&(cw.scrollWidth>cw.clientWidth+1||cw.scrollHeight>cw.clientHeight+1))out.problems.push('fit view needs scrollbars');
   out.zoom=Math.round(zoom*100)+'%'}
 return JSON.stringify(out)})()"""
        WHEEL_JS = r"""(function(){var w=document.getElementById('imgwrap'),wr=w.getBoundingClientRect();zoomBy(4/zoom);
 var cx=wr.left+wr.width*.45,cy=wr.top+wr.height*.55,cv=document.getElementById('cv'),r=cv.getBoundingClientRect(),ix=(cx-r.left)/zoom,iy=(cy-r.top)/zoom,z0=zoom,drift=0;
 function ev(dy){w.dispatchEvent(new WheelEvent('wheel',{deltaY:dy,clientX:cx,clientY:cy,bubbles:true,cancelable:true}));var r2=cv.getBoundingClientRect();drift=Math.max(drift,Math.abs(r2.left+ix*zoom-cx),Math.abs(r2.top+iy*zoom-cy))}
 ev(-100);ev(-100);ev(-100);var zin=zoom;ev(100);ev(100);ev(100);var zout=zoom;document.getElementById('zfit').click();
 return JSON.stringify({z0:z0,zin:zin,zout:zout,drift:drift,refit:fitMode})})()"""

        def design_stage(next_stage, editor_open):
            """Design language, enforced on the real page: every dialog fits the window with its footer buttons visible and its titles unclipped; the image
            editor fills the window and centers the image at any size; the wheel zooms about the cursor; alt+letter works inside a dialog and never
            reaches the main screen behind it."""
            problems = []
            steps = []

            def js(code, cb):
                page.runJavaScript(code, lambda raw: cb(json.loads(raw) if isinstance(raw, str) else raw))

            def measure(label, done):
                def got(d):
                    if shot:  # visual review: dist/design-<label>.png next to the main screenshot
                        fn = os.path.join(os.path.dirname(shot), "design-" + re.sub(r"[^a-z0-9x]+", "-", label.lower()).strip("-") + ".png")
                        view.grab().save(fn)
                    for pr in d.get("problems", []):
                        problems.append("%s: %s" % (label, pr))
                    print("design: %-22s %s (%dx%d%s%s)" % (label, "ok" if not d.get("problems") else "NO - " + "; ".join(d["problems"]), d.get("vw", 0), d.get("vh", 0),
                                                           ", zoom " + d["zoom"] if d.get("zoom") else "", ", body scrolls" if d.get("bodyScrolls") else ""))
                    done()
                js(DESIGN_JS, got)

            def at(w, h, label):
                def step(done):
                    view.resize(w, h)
                    QTimer.singleShot(900, lambda: measure("%s %dx%d" % (label, w, h), done))
                return step

            def run(i=0):
                if i < len(steps):
                    steps[i](lambda: run(i + 1))
                    return
                view.resize(1500, 920)
                ok_ = not problems
                print("design language checks:", "yes" if ok_ else "NO (%d problems)" % len(problems))
                state["good"] = state["good"] and ok_
                next_stage()

            def wheel(done):
                def got(d):
                    good = d["zin"] > d["z0"] * 1.4 and abs(d["zout"] - d["z0"]) < d["z0"] * 0.02 and d["drift"] < 2.0 and d["refit"]
                    print("design: wheel zoom about the cursor:", "yes" if good else "NO", "(%.0f%% -> %.0f%% -> %.0f%%, drift %.2fpx, fit button refits: %s)" % (
                        d["z0"] * 100, d["zin"] * 100, d["zout"] * 100, d["drift"], d["refit"]))
                    if not good:
                        problems.append("wheel zoom does not hold the point under the cursor")
                    done()
                js(WHEEL_JS, got)

            def close_editor(done):
                page.runJavaScript("document.getElementById('imgskip').click();0")
                QTimer.singleShot(600, done)

            def dialog(label, open_js, close_js, extra=None):
                def step(done):
                    view.resize(1280, 720)
                    page.runJavaScript(open_js)

                    def after():
                        def closed():
                            page.runJavaScript(close_js)
                            QTimer.singleShot(400, done)
                        measure(label + " 1280x720", (lambda: extra(closed)) if extra else closed)
                    QTimer.singleShot(2500, after)
                return step

            def keys(done):
                """alt+u presses 'custom' in the strip dialog; alt+e (add terms on the main screen) must NOT open the terms dialog behind it."""
                code = ("(function(){function k(c){document.dispatchEvent(new KeyboardEvent('keydown',{key:c,altKey:true,bubbles:true,cancelable:true}))}"
                        "k('u');var a=curLevel();k('e');var b=curLevel();k('u');"
                        "return JSON.stringify({custom:a,everything:b,terms:document.getElementById('termdlg').open,open:document.querySelectorAll('dialog[open]').length})})()")

                def got(d):
                    good = d["custom"] == "custom" and d["everything"] == "everything" and not d["terms"] and d["open"] == 1
                    print("design: alt+letter stays inside the dialog:", "yes" if good else "NO", d)
                    if not good:
                        problems.append("alt+letter keys are not handled by the open dialog")
                    done()
                js(code, got)

            if editor_open:
                for (w, h) in ((1280, 720), (1500, 920), (1920, 1080), (2560, 1300)):
                    steps.append(at(w, h, "editor"))
                steps.append(wheel)
                steps.append(close_editor)
            fake = "[new File([new Uint8Array(40)],'a.jpg',{type:'image/jpeg'}),new File([new Uint8Array(40)],'b.jpg',{type:'image/jpeg'})]"
            steps.append(dialog("redact selection", "(function(){var t=document.getElementById('ta');t.value='Name: Jordan Rivera';t.focus();t.setSelectionRange(6,19);actBlock()})();0",
                                "document.getElementById('reddlg').close();0"))
            steps.append(dialog("add terms", "document.getElementById('b-terms').click();0", "document.getElementById('termdlg').close();0"))
            steps.append(dialog("what are we washing", "imgMode=null;routeImages(%s,null);0" % fake, "document.getElementById('imgchoice').close();0"))
            steps.append(dialog("strip metadata", "archiveInfo=[{file:{name:'x.zip'},name:'x.zip',photos:6,others:[{name:'a.json'},{name:'b.mp4'}],unsup:[{name:'c.heic'}],junk:2}];openStrip(%s);0" % fake,
                                "document.getElementById('stripdlg').close();0", keys))
            QTimer.singleShot(300, run)

        def align_stage(next_stage):
            """Regression: the flagged banner once pushed the clean pane's text down so the two panes' lines no longer lined up."""
            page.runJavaScript("window.__forceFlag='possible PII remained (email)';preview(true);0")
            measure = ("JSON.stringify({ta:document.getElementById('ta').getBoundingClientRect().top,"
                       "live:document.getElementById('live').getBoundingClientRect().top,"
                       "banner:document.getElementById('flagbar').style.display,"
                       "h1:document.getElementById('ta').getBoundingClientRect().height,"
                       "h2:document.getElementById('live').getBoundingClientRect().height})")

            def cb2(raw):
                d = json.loads(raw)
                aligned = abs(d["ta"] - d["live"]) < 1.0 and abs(d["h1"] - d["h2"]) < 1.0
                print("lines aligned across both panes with the flagged banner showing:", "yes" if aligned and d["banner"] == "block" else "NO",
                      "(banner=%s, top diff=%.1fpx, height diff=%.1fpx)" % (d["banner"], abs(d["ta"] - d["live"]), abs(d["h1"] - d["h2"])))
                state["good"] = state["good"] and aligned and d["banner"] == "block"
                page.runJavaScript("window.__forceFlag=null;preview(true);0")

                def check_theme():
                    navy = "#1a1d2d" in app.styleSheet()
                    print("Qt dialogs follow the page theme (navy applied):", "yes" if navy else "NO")
                    state["good"] = state["good"] and navy
                    page.runJavaScript("setTheme('kvm');0")
                    QTimer.singleShot(600, wrap_check)

                def wrap_check():
                    """Word wrap (alt+w): the demo's long lines wrap in both panes and every clean line starts level with its dirty line; sync scroll maps by line."""
                    page.runJavaScript("document.dispatchEvent(new KeyboardEvent('keydown',{key:'w',altKey:true,bubbles:true,cancelable:true}));0")
                    probe = ("(function(){var ta=document.getElementById('ta'),lv=document.getElementById('live'),ls=lv.querySelectorAll('.ln'),t=dirtyTops||[],o=ls.length?ls[0].offsetTop:0,mx=0;"
                             "for(var i=0;i<ls.length&&i<t.length-1;i++)mx=Math.max(mx,Math.abs((ls[i].offsetTop-o)-t[i]));"
                             "var cs=getComputedStyle(ta),inner=ta.scrollHeight-parseFloat(cs.paddingTop)-parseFloat(cs.paddingBottom);"
                             "var lh=parseFloat(getComputedStyle(lv).lineHeight)||19,wrapped=t.length>1&&t[t.length-1]>(t.length-1)*lh*1.2;"
                             "return JSON.stringify({on:wrapOn(),lines:ls.length,dirty:t.length-1,diff:mx,mirror:(ta.scrollHeight>ta.clientHeight+1?Math.abs(inner-(t[t.length-1]||0)):Math.max(0,(t[t.length-1]||0)-inner)),wrapped:wrapped})})()")

                    def scrolled(d):
                        js2 = ("(function(){var ta=document.getElementById('ta'),lv=document.getElementById('live');"
                               "return JSON.stringify({ta:ta.scrollTop,live:lv.scrollTop,max:ta.scrollHeight-ta.clientHeight})})()")

                        def got2(raw2):
                            s = json.loads(raw2)
                            synced = s["max"] <= 0 or abs(s["ta"] - s["live"]) <= 2
                            good = d["on"] and d["wrapped"] and d["lines"] == d["dirty"] and d["diff"] <= 1.5 and d["mirror"] < 3 and synced
                            print("word wrap: lines wrap and stay aligned across both panes:", "yes" if good else "NO",
                                  "(%d lines, max line offset %.1fpx, mirror vs textarea %.1fpx, sync scroll %s)" % (d["lines"], d["diff"], d["mirror"], "ok" if synced else "OFF"))
                            state["good"] = state["good"] and good
                            page.runJavaScript("document.dispatchEvent(new KeyboardEvent('keydown',{key:'w',altKey:true,bubbles:true,cancelable:true}));0")
                            QTimer.singleShot(800, big_check)

                        page.runJavaScript("document.getElementById('ta').scrollTop=40;0")
                        QTimer.singleShot(500, lambda: page.runJavaScript(js2, got2))
                    QTimer.singleShot(1500, lambda: page.runJavaScript(probe, lambda raw: scrolled(json.loads(raw))))
                def manual_check():
                    """'redact nothing' leaves the text alone except the user's selection, which is redacted with the chosen mask."""
                    page.runJavaScript("newWin('manual.txt','Name: Jordan Rivera mail alice.example@example.com');toggleManual(true);0")
                    probe = ("JSON.stringify({live:document.getElementById('live').innerText,bar:document.getElementById('flagbar').className,"
                             "shown:document.getElementById('flagbar').style.display})")

                    def step2(d1):
                        page.runJavaScript("api('/api/block',{term:'Jordan Rivera',label:'name'}).then(function(){relist()});0")

                        def step3(d2):
                            good = ("alice.example@example.com" in d1["live"] and "Jordan Rivera" in d1["live"] and "manual" in d1["bar"] and d1["shown"] == "block"
                                    and "<NAME>" in d2["live"] and "Jordan Rivera" not in d2["live"] and "alice.example@example.com" in d2["live"])
                            print("redact nothing + 'redact selection as <NAME>':", "yes" if good else "NO")
                            if shot:
                                view.grab().save(os.path.join(os.path.dirname(shot), "manual-mode.png"))
                            state["good"] = state["good"] and good
                            page.runJavaScript("api('/api/block/reset',{}).then(function(){toggleManual(false)});0")
                            QTimer.singleShot(1500, next_stage)
                        QTimer.singleShot(1500, lambda: page.runJavaScript(probe, lambda raw: step3(json.loads(raw))))
                    QTimer.singleShot(1500, lambda: page.runJavaScript(probe, lambda raw: step2(json.loads(raw))))

                def big_check():
                    """A 3 MB / 20k-line file (the 8 MB limit is gone): washed once with a spinner; copy/download refuse stale output while it runs."""
                    page.runJavaScript("(function(){var L=[];for(var i=0;i<20000;i++)L.push('2026-11-17 INFO req '+i+' user=u'+i+'@example.com from 203.0.113.'+(i%250)+' padding padding padding padding padding padding padding');"
                                       "var t=L.join('\\n');newWin('big.log',t);window.__bigGuard=isWashing();actCopy();return t.length})()",
                                       lambda n: QTimer.singleShot(1000, lambda: poll_big(n, 0)))

                def poll_big(n, tries):
                    js = ("JSON.stringify({w:isWashing(),guard:window.__bigGuard,lines:(lastOut.match(/\\n/g)||[]).length+1,leak:lastOut.indexOf('@example.com')>=0,"
                          "warned:document.getElementById('console').innerText.indexOf('still washing')>=0})")

                    def got(raw):
                        d = json.loads(raw)
                        if d["w"] and tries < 40:
                            QTimer.singleShot(1000, lambda: poll_big(n, tries + 1))
                            return
                        good = not d["w"] and d["lines"] == 20000 and not d["leak"] and d["guard"] and d["warned"]
                        print("big file (%.1f MB, 20000 lines) washed in the window:" % (n / 1e6), "yes" if good else "NO",
                              "| copy refused while washing:", d["warned"], "| %d lines out" % d["lines"])
                        state["good"] = state["good"] and good
                        tmp = os.path.join(os.environ.get("HOME", "/tmp"), "srcs")
                        os.makedirs(os.path.join(tmp, "tree", "sub"), exist_ok=True)
                        for fn in (os.path.join(tmp, "notes.log"), os.path.join(tmp, "tree", "sub", "IMG_9.png")):
                            open(fn, "w").close()
                        _record_sources([os.path.join(tmp, "notes.log")])
                        _record_sources([os.path.join(tmp, "tree")])
                        sd_ok = save_start_dir("notes.clean.log") == tmp and save_start_dir("IMG_9.clean.jpg") == os.path.join(tmp, "tree", "sub")
                        print("save dialog starts in the original file's folder:", "yes" if sd_ok else "NO")
                        state["good"] = state["good"] and sd_ok
                        manual_check()
                    page.runJavaScript(js, got)
                page.runJavaScript("setTheme('navy');0")
                QTimer.singleShot(1200, check_theme)
            QTimer.singleShot(1800, lambda: page.runJavaScript(measure, cb2))

        def check():
            js = ("JSON.stringify({live:document.getElementById('live').innerText,"
                  "eng:!!document.querySelector('#st-eng .ok'),ocr:!!document.querySelector('#st-ocr .ok'),"
                  "net:document.getElementById('st-net').innerText,native:!!window.__NATIVE__})")

            def cb(raw):
                d = json.loads(raw)
                washed = ("<IPV4>" in d["live"] and "alice.example" not in d["live"] and "203.0.113.42" not in d["live"])
                print("native bridge:", d["native"], "| net:", d["net"].strip())
                print("engine indicator ok:", d["eng"], "| ocr indicator ok:", d["ocr"])
                print("demo washed through the bridge:", "yes" if washed else "NO")
                state["good"] = washed and d["native"] and d["eng"] and d["ocr"]
                if shot:
                    print("screenshot:", "saved" if view.grab().save(shot) else "FAILED")
                if "--image" in sys.argv:  # real screenshot through the bundled tesseract (regression: configs/ once missing)
                    try:
                        res = core.wash_image(open(arg("--image"), "rb").read())
                        img_ok = bool(res and len(res["shapes"]) > 0 and not any("No text detected" in w for w in res["warn"]))
                        print("image fixture washed by bundled OCR:", "yes (%d shapes)" % len(res["shapes"]) if img_ok else "NO")
                    except Exception as e:
                        img_ok = False
                        print("image fixture washed by bundled OCR: NO (%s)" % type(e).__name__)
                    state["good"] = state["good"] and img_ok
                try:  # the metadata stripper must work in the bundled Python/Pillow too
                    import strip as _strip
                    from PIL import Image as _Image
                    import io as _io
                    _im = _Image.new("RGB", (64, 48), (10, 20, 30))
                    _ex = _Image.Exif()
                    _ex[0x010F] = "FakeCam"
                    _b = _io.BytesIO()
                    _im.save(_b, "JPEG", exif=_ex.tobytes())
                    _out, _ext, _rep = _strip.strip(_b.getvalue())
                    strip_ok = _ext == "jpg" and _rep["verified"] and b"FakeCam" not in _out
                except Exception:
                    strip_ok = False
                print("metadata strip works in the bundled Python:", "yes" if strip_ok else "NO")
                state["good"] = state["good"] and strip_ok
                print("faces available (OpenCV + pinned model):", core.faces_available())
                state["good"] = state["good"] and (core.faces_available() or not expect_faces)
                nodesign = lambda: design_stage(finish, False)
                align_stage((lambda: strip_stage(editor_stage if editor_img else nodesign)) if strip_img else (editor_stage if editor_img else nodesign))
            page.runJavaScript(js, cb)

        def poll_demo():  # wait for the page, then click "load demo"
            def cb(ok):
                QTimer.singleShot(5000, check) if ok else QTimer.singleShot(1000, poll_demo)
            page.runJavaScript("(function(){var b=document.getElementById('b-demo');if(!b)return false;b.click();return true})()", cb)
        QTimer.singleShot(2000, poll_demo)
        QTimer.singleShot(240000, lambda: (print("SELFTEST TIMEOUT"), app.exit(3)))   # the stages run one after another (batch alone waits ~20s)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
