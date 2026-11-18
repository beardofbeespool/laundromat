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
core.TRACE_HOOK = trace
trace('python modules imported (core, api)')
from PyQt6.QtCore import (QFile, QIODevice, QObject, QStandardPaths, Qt, QTimer, QUrl,  # noqa: E402
                          pyqtSignal, pyqtSlot, QCoreApplication)
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtWebChannel import QWebChannel  # noqa: E402
from PyQt6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineScript,  # noqa: E402
                                   QWebEngineSettings, QWebEngineUrlRequestInterceptor)
from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

BASE_URL = "https://laundromat.invalid/"  # valid origin for localStorage/clipboard; never actually fetched
ALLOWED_SCHEMES = {"data", "blob", "about", "qrc"}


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

    def createWindow(self, _type):
        return None

    def javaScriptConfirm(self, origin, msg):
        return QMessageBox.question(self.win, "Laundromat", msg) == QMessageBox.StandardButton.Yes

    def javaScriptAlert(self, origin, msg):
        QMessageBox.information(self.win, "Laundromat", msg)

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
    app.setApplicationName("Laundromat")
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
        QMessageBox.critical(None, "Laundromat", str(e))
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
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, True)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanPaste, True)
    page.scripts().insert(inject_script())

    bridge = Bridge()
    channel = QWebChannel(page)
    channel.registerObject("bridge", bridge)
    page.setWebChannel(channel, QWebEngineScript.ScriptWorldId.MainWorld)

    SAVES = []

    def on_download(d):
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
            # Qt's own (non-native) dialog, parented to the app window and kept on top. The system portal dialog used before could
            # open BEHIND the app window, so saving looked like it did nothing.
            dlg = QFileDialog(view, "Save cleaned file")
            dlg.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
            dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
            dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            dlg.setDirectory(BATCH["dir"] or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
            dlg.selectFile(name)
            dlg.resize(780, 500)
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            if not dlg.exec():
                d.cancel()
                return
            path = dlg.selectedFiles()[0]
            if BATCH["on"]:
                BATCH["dir"] = os.path.dirname(path)
        d.setDownloadDirectory(os.path.dirname(path))
        d.setDownloadFileName(os.path.basename(path))
        d.accept()
    profile.downloadRequested.connect(on_download)

    with open(os.path.join(HERE, "laundromat.html"), "rb") as fh:
        html = fh.read().decode("utf-8").replace("__TOKEN__", "native").replace("__VERSION__", api.VERSION)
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
                QMessageBox.critical(view, "Laundromat", core.READY_ERR)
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
                    finish()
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
                print("archive dropped: strip dialog opened with an archive summary:", "yes" if d1.get("open") and d1.get("arc") == "block" and "6 photos" in d1.get("text", "") else "NO",
                      "|", d1.get("text", "").replace("\n", " ")[:150])
                ok_ = ok_ and d1.get("open") and d1.get("arc") == "block" and "6 photos" in d1.get("text", "") and "NOT be in the output" in d1.get("text", "")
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
                page.runJavaScript("document.getElementById('strip-go').click();0")
                QTimer.singleShot(9000, lambda: page.runJavaScript(
                    "JSON.stringify({sum:document.getElementById('spsum').innerText,done:document.getElementById('sp-done').style.display})",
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
                                       "done:document.getElementById('sp-done').style.display,fill:document.getElementById('spfill').style.width})",
                                       lambda raw: (res.__setitem__(mode, json.loads(raw)), then()))
                QTimer.singleShot(9000, probe)

            def finish_batch():
                zips = [s for s in SAVES if s.endswith(".zip")]
                files = [s for s in SAVES if not s.endswith(".zip")]
                ok_ = True
                zr = res.get("zip", {})
                print("batch (zip): summary shown:", "yes" if "stripped" in zr.get("sum", "") and zr.get("done") == "inline-block" and zr.get("fill") == "100%" else "NO",
                      "| rows:", zr.get("rows"), "|", zr.get("sum", "").replace("\n", " ")[:110])
                ok_ = ok_ and "stripped" in zr.get("sum", "") and zr.get("done") == "inline-block"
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
                print("batch (individual files): %d saved to one folder after a single prompt, all verified clean: %s" % (len(files), "yes" if files_ok else "NO"))
                ok_ = ok_ and files_ok
                if batch_shot:
                    print("batch screenshot:", "saved" if view.grab().save(batch_shot) else "FAILED")
                state["good"] = state["good"] and ok_
                page.runJavaScript("document.getElementById('sp-done').click();0")
                QTimer.singleShot(400, (lambda: archive_stage(next_stage)) if archive_zip else next_stage)

            def second():
                page.runJavaScript("document.getElementById('sp-done').click();openStrip(window.__bf);0")
                QTimer.singleShot(3500, lambda: run_mode("files", finish_batch))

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
                QTimer.singleShot(600, next_stage)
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
                align_stage((lambda: strip_stage(editor_stage if editor_img else finish)) if strip_img else (editor_stage if editor_img else finish))
            page.runJavaScript(js, cb)

        def poll_demo():  # wait for the page, then click "load demo"
            def cb(ok):
                QTimer.singleShot(5000, check) if ok else QTimer.singleShot(1000, poll_demo)
            page.runJavaScript("(function(){var b=document.getElementById('b-demo');if(!b)return false;b.click();return true})()", cb)
        QTimer.singleShot(2000, poll_demo)
        QTimer.singleShot(90000, lambda: (print("SELFTEST TIMEOUT"), app.exit(3)))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
