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

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

SELFTEST = "--selftest" in sys.argv
if SELFTEST:
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --no-sandbox")
if os.environ.get("APPIMAGE") or os.environ.get("LAUNDROMAT_NO_SANDBOX"):
    # An AppImage can't carry a setuid chrome-sandbox. Acceptable here: the window only ever shows
    # its own page, and every network request is blocked below.
    os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")

import api  # noqa: E402
import core  # noqa: E402
from PyQt6.QtCore import (QFile, QIODevice, QObject, QStandardPaths, Qt, QTimer, QUrl,  # noqa: E402
                          pyqtSignal, pyqtSlot, QCoreApplication)
from PyQt6.QtWebChannel import QWebChannel  # noqa: E402
from PyQt6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineScript,  # noqa: E402
                                   QWebEngineSettings, QWebEngineUrlRequestInterceptor)
from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

BASE_URL = "https://laundromat.invalid/"  # valid origin for localStorage/clipboard; never actually fetched
ALLOWED_SCHEMES = {"data", "blob", "about", "qrc"}


class Bridge(QObject):
    """JS -> Python. Work runs on a thread so OCR never freezes the window."""
    result = pyqtSignal(str, str)

    @pyqtSlot(str, str, str)
    def call(self, cid, route, payload):
        threading.Thread(target=self._run, args=(cid, route, payload), daemon=True).start()

    def _run(self, cid, route, payload):
        try:
            if route == "/api/status":
                out = api.status("native")
            else:
                out = api.handle(route, json.loads(payload or "{}"))
        except core.UserError as e:
            out = {"error": str(e)}
        except Exception as e:  # never leak content in errors
            out = {"error": "Internal error (%s). Nothing was returned." % type(e).__name__}
        self.result.emit(cid, json.dumps(out))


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
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName("Laundromat")
    app.setDesktopFileName("laundromat")
    try:
        if core.engine is None:
            raise core.UserError("The pii-guard engine was not found at %s.\nInstall it there or set LAUNDROMAT_ENGINE_DIR."
                                 % core.ENGINE_DIR.replace(os.path.expanduser("~"), "~"))
        core.self_test()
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

    def on_download(d):
        start = os.path.join(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation),
                             d.downloadFileName())
        path, _ = QFileDialog.getSaveFileName(view, "Save cleaned file", start)
        if not path:
            d.cancel()
            return
        d.setDownloadDirectory(os.path.dirname(path))
        d.setDownloadFileName(os.path.basename(path))
        d.accept()
    profile.downloadRequested.connect(on_download)

    with open(os.path.join(HERE, "laundromat.html"), "rb") as fh:
        html = fh.read().decode("utf-8").replace("__TOKEN__", "native").replace("__VERSION__", api.VERSION)
    view.setWindowTitle("Laundromat")
    view.resize(1500, 920)
    page.setHtml(html, QUrl(BASE_URL))
    view.show()

    if SELFTEST:
        shot = sys.argv[sys.argv.index("--shot") + 1] if "--shot" in sys.argv else None
        result = {"code": 1}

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
                good = washed and d["native"] and d["eng"] and d["ocr"]
                if shot:
                    print("screenshot:", "saved" if view.grab().save(shot) else "FAILED")
                if "--image" in sys.argv:  # real screenshot through the bundled tesseract (regression: configs/ once missing)
                    try:
                        res = core.wash_image(open(sys.argv[sys.argv.index("--image") + 1], "rb").read())
                        img_ok = bool(res and res["auto_boxes"] > 0 and not any("No text detected" in w for w in res["warn"]))
                        print("image fixture washed by bundled OCR:", "yes (%d boxes)" % res["auto_boxes"] if img_ok else "NO")
                    except Exception as e:
                        img_ok = False
                        print("image fixture washed by bundled OCR: NO (%s)" % type(e).__name__)
                    good = good and img_ok
                print("SELFTEST", "PASS" if good else "FAIL")
                app.exit(0 if good else 1)
            page.runJavaScript(js, cb)

        def poll_demo():  # wait for the page, then click "load demo"
            def cb(ok):
                QTimer.singleShot(5000, check) if ok else QTimer.singleShot(1000, poll_demo)
            page.runJavaScript("(function(){var b=document.getElementById('b-demo');if(!b)return false;b.click();return true})()", cb)
        QTimer.singleShot(2000, poll_demo)
        QTimer.singleShot(40000, lambda: (print("SELFTEST TIMEOUT"), app.exit(3)))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
