#!/usr/bin/env python3
"""laundromat: wash PII out of text, files and images. Fully local. No API, no keys, no network calls.

    laundromat serve [--host H] [--port P]     web UI (default 127.0.0.1:8765)
    some-command | laundromat wash [--strict]  stdin -> stdout filter (exit 3 withheld, 4 = flagged: redacted but review it)
    laundromat wash FILE... [-r] [-o DIR]      writes NAME.clean.EXT next to (or into DIR); never in place
    laundromat blacklist add-stdin|add|check|remove|count   shared hashed blacklist (replaces pii-blacklist)
    laundromat strip FILE|ARCHIVE.zip... [--level ...] [--inspect]   metadata only, JPEG/PNG pixels untouched (.zip -> .clean.zip)
    laundromat check                           self-test the engine, OCR and canary

Self-hosting on a LAN: `serve --host 0.0.0.0` REQUIRES LAUNDROMAT_PASSWORD (HTTP basic auth, any username).
"""
import argparse
import atexit
import base64
import hmac
import json
import os
import secrets
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import api  # noqa: E402
import core  # noqa: E402

VERSION = api.VERSION
TOKEN = secrets.token_urlsafe(24)
CFG = {"host": "127.0.0.1", "port": 8765, "password": None}
MAX_BODY = 80 * 1024 * 1024
LOOPBACK = ("127.0.0.1", "localhost", "::1")


# --------------------------------------------------------------------------- web
class Handler(BaseHTTPRequestHandler):
    server_version = "laundromat"

    def log_message(self, *a):  # never log anything
        pass

    def _json(self, obj, code=200):
        data = api.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _guard(self):
        """Host check (loopback binds) and password (LAN binds)."""
        if CFG["host"] in LOOPBACK and self.headers.get("Host", "") not in (
                "127.0.0.1:%d" % CFG["port"], "localhost:%d" % CFG["port"]):
            self._json({"error": "bad host"}, 403)
            return False
        if CFG["password"]:
            h = self.headers.get("Authorization", "")
            ok = False
            if h.startswith("Basic "):
                try:
                    pw = base64.b64decode(h[6:]).decode("utf-8", "replace").partition(":")[2]
                    ok = hmac.compare_digest(pw.encode(), CFG["password"].encode())
                except Exception:
                    ok = False
            if not ok:
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="laundromat"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return False
        return True

    def do_GET(self):
        if not self._guard():
            return
        if self.path.split("#")[0] == "/":
            with open(os.path.join(HERE, "laundromat.html"), "rb") as fh:  # re-read each time: edit + reload
                page = fh.read().replace(b"__TOKEN__", TOKEN.encode()).replace(b"__VERSION__", VERSION.encode())
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "img-src data: blob: 'self'; connect-src 'self'")
            self.end_headers()
            self.wfile.write(page)
        elif self.path.split("?")[0] == "/_wait" and os.environ.get("LAUNDROMAT_DEV") == "1":  # dev only: lets headless screenshots wait for fetches (?s=SECONDS, max 25)
            try:
                time.sleep(min(25.0, float(self.path.partition("s=")[2] or 3)))
            except ValueError:
                time.sleep(3)
            self.send_response(204)
            self.end_headers()
        elif self.path == "/api/status":
            if self.headers.get("X-Laundromat-Token") != TOKEN:
                return self._json({"error": "bad token"}, 403)
            self._json(api.status("%s:%d" % (CFG["host"], CFG["port"]), CFG["password"]))
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._guard():
            return
        if self.headers.get("X-Laundromat-Token") != TOKEN:
            return self._json({"error": "forbidden"}, 403)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > MAX_BODY:
                return self._json({"error": "Request too large."}, 413)
            p = json.loads(self.rfile.read(n) or b"{}")
            return self._json(api.handle(self.path, p))
        except core.UserError as e:
            return self._json({"error": str(e)}, 400)
        except Exception as e:  # never leak content in errors
            return self._json({"error": "Internal error (%s). Nothing was returned." % type(e).__name__}, 500)


def serve(host, port):
    pw = os.environ.get("LAUNDROMAT_PASSWORD") or None
    if host not in LOOPBACK and not pw:
        sys.exit("laundromat: refusing to bind %s without LAUNDROMAT_PASSWORD set (raw text would cross the network)." % host)
    CFG.update(host=host, port=port, password=pw)
    core.self_test()
    pidfile = os.path.join(HERE, ".laundromat-%d.pid" % port)  # per port, so run.sh restarts the right instance
    with open(pidfile, "w") as fh:
        fh.write(str(os.getpid()))

    def _cleanup():
        try:
            if open(pidfile).read().strip() == str(os.getpid()):
                os.remove(pidfile)
        except OSError:
            pass
    atexit.register(_cleanup)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # run atexit cleanup on kill
    print("laundromat %s | self-test OK | OCR %s | http://%s:%d/%s" % (
        VERSION, "ok" if core.have_tesseract() else "MISSING (images blocked)", host, port,
        " | password required" if pw else ""))
    try:
        ThreadingHTTPServer((host, port), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\nlaundromat: bye")


# --------------------------------------------------------------------------- cli
def out_path(src, outdir, kind, img_ext=None):
    base, ext = os.path.splitext(os.path.basename(src))
    name = "%s.clean%s" % (base, ("." + (img_ext or "png")) if kind == "image" else ext)
    return os.path.join(outdir or os.path.dirname(os.path.abspath(src)), name)


def cmd_wash(a):
    core.STRICT = bool(a.strict)
    core.self_test()
    if not a.paths:  # stdin -> stdout filter; prints nothing raw on failure
        raw = sys.stdin.buffer.read().decode("utf-8", "replace")
        out, info = core.sanitize_info(raw)
        sys.stdout.buffer.write(out.encode("utf-8", "replace"))
        sys.stdout.flush()
        if info.get("withheld"):
            print("laundromat: output withheld (%s)" % info.get("why"), file=sys.stderr)
            return 3
        if info.get("flagged"):
            print("laundromat: WARNING output may still contain PII (%s); review it" % info.get("why"), file=sys.stderr)
            return 4
        return 0
    files = []
    for p in a.paths:
        if os.path.isdir(p):
            if not a.recursive:
                print("laundromat: %s is a directory (use -r)" % p, file=sys.stderr)
                continue
            for root, _, names in os.walk(p):
                files += [os.path.join(root, n) for n in sorted(names)]
        else:
            files.append(p)
    rc = 0
    for f in files:
        if ".clean." in os.path.basename(f):
            continue
        try:
            with open(f, "rb") as fh:
                data = fh.read()
            kind, out, info = core.wash_bytes(data)
            if info.get("withheld"):
                print("WITHHELD %s (%s)" % (f, info.get("why")), file=sys.stderr)
                rc = 3
                continue
            if info.get("flagged"):
                print("FLAGGED  %s (%s): review before use" % (f, info.get("why")), file=sys.stderr)
                rc = rc or 4
            dest = out_path(f, a.output, kind, info.get("ext"))
            if os.path.exists(dest) and not a.force:
                print("EXISTS   %s (use --force)" % dest, file=sys.stderr)
                rc = rc or 1
                continue
            if a.output:
                os.makedirs(a.output, exist_ok=True)
            with open(dest, "wb") as fh:
                fh.write(out)
            note = "  (images: auto-redaction only, review before use)" if kind == "image" else ""
            print("washed   %s -> %s  [%d redactions]%s" % (f, dest, info.get("redactions", 0), note))
        except core.UserError as e:
            print("SKIPPED  %s: %s" % (f, e), file=sys.stderr)
            rc = rc or 1
    return rc


_IMG_EXT = {".jpg", ".jpeg", ".jpe", ".png", ".webp", ".tif", ".tiff", ".gif", ".bmp"}
_MAX_ENTRY = 600 * 1024 * 1024   # refuse absurd entries (zip bombs)


def _is_junk(name):
    """macOS/Windows bookkeeping files that ride along in archives: ignored (neither cleaned nor counted as 'other')."""
    base = name.replace("\\", "/").split("/")[-1]
    return name.startswith("__MACOSX/") or base.startswith("._") or base in (".DS_Store", "Thumbs.db", "desktop.ini")


def _safe_member(name):
    parts = [p for p in name.replace("\\", "/").split("/") if p and p not in (".", "..")]
    return "/".join(parts)


def strip_archive(path, a, remove):
    """photos.zip -> photos.clean.zip. Photos are stripped (folder structure kept); everything else is left OUT unless --include-other."""
    import collections
    import strip
    import zipfile
    dest = os.path.join(a.output or os.path.dirname(os.path.abspath(path)),
                        os.path.splitext(os.path.basename(path))[0] + ".clean.zip")
    if os.path.exists(dest) and not a.force:
        print("EXISTS   %s (use --force)" % dest, file=sys.stderr)
        return 1
    if a.output:
        os.makedirs(a.output, exist_ok=True)
    skipped, st = collections.Counter(), {"ok": 0, "warn": 0, "err": 0, "copied": 0, "bin": 0, "bout": 0, "junk": 0}
    tmp = dest + ".part"
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as zout:
        used = set()

        def unique(n):
            base, ext = os.path.splitext(n)
            cand, k = n, 1
            while cand.lower() in used:
                cand = "%s (%d)%s" % (base, k, ext)
                k += 1
            used.add(cand.lower())
            return cand
        for info in zin.infolist():
            if info.is_dir():
                continue
            if _is_junk(info.filename):
                st["junk"] += 1
                continue
            name = _safe_member(info.filename)
            ext = os.path.splitext(name)[1].lower()
            enc = bool(info.flag_bits & 1)
            if ext in _IMG_EXT and not enc:
                if info.file_size > _MAX_ENTRY:
                    print("SKIPPED  %s: entry too large" % info.filename, file=sys.stderr)
                    st["err"] += 1
                    continue
                try:
                    data = zin.read(info)
                    out, e, rep = strip.strip(data, level=a.level, remove=remove, keep_orientation=not a.drop_orientation,
                                              keep_icc=not a.drop_icc)
                    zout.writestr(unique(os.path.splitext(name)[0] + ".clean." + e), out)
                    st["bin"] += rep["bytes_in"]
                    st["bout"] += rep["bytes_out"]
                    if rep["verified"]:
                        st["ok"] += 1
                    else:
                        st["warn"] += 1
                        print("WARNING  %s: could not verify it is clean (%s)" % (info.filename, ", ".join(rep["leftover"])), file=sys.stderr)
                except (ValueError, zipfile.BadZipFile, RuntimeError) as e:
                    st["err"] += 1
                    print("SKIPPED  %s: %s" % (info.filename, e), file=sys.stderr)
            elif a.include_other and not enc and info.file_size <= _MAX_ENTRY:
                zout.writestr(unique(name), zin.read(info), compress_type=zipfile.ZIP_DEFLATED)
                st["copied"] += 1
            else:
                skipped[ext or "(no extension)"] += 1
    os.replace(tmp, dest)
    print("stripped %s -> %s\n         %d photo(s) stripped and verified clean, %d not verified, %d failed; %d -> %d bytes" % (
        path, dest, st["ok"], st["warn"], st["err"], st["bin"], st["bout"]))
    if st["copied"]:
        print("         %d other file(s) copied UNCHANGED (not cleaned)" % st["copied"])
    if skipped:
        print("         NOT in the output (not cleaned): " + ", ".join("%s x%d" % kv for kv in skipped.most_common()))
    if st["junk"]:
        print("         ignored %d bookkeeping file(s) (__MACOSX, ._*, .DS_Store, Thumbs.db)" % st["junk"])
    return 4 if (st["warn"] or st["err"]) else 0


def cmd_strip(a):
    """Strip metadata only: no OCR, no face detection, no pixel changes for JPEG/PNG."""
    import strip
    files = []
    for p in a.paths:
        if os.path.isdir(p):
            if not a.recursive:
                print("laundromat: %s is a directory (use -r)" % p, file=sys.stderr)
                continue
            for root, _, names in os.walk(p):
                files += [os.path.join(root, n) for n in sorted(names)]
        else:
            files.append(p)
    remove = [x for x in (a.remove or "").split(",") if x]
    rc = 0
    for f in files:
        if ".clean." in os.path.basename(f):
            continue
        if f.lower().endswith(".zip"):
            import zipfile
            if not zipfile.is_zipfile(f):
                print("SKIPPED  %s: not a readable ZIP" % f, file=sys.stderr)
                rc = rc or 1
                continue
            if a.inspect:
                with zipfile.ZipFile(f) as z:
                    real = [i for i in z.infolist() if not i.is_dir() and not _is_junk(i.filename)]
                    photos = [i for i in real if os.path.splitext(i.filename)[1].lower() in _IMG_EXT]
                    others = [i for i in real if i not in photos]
                    junk = sum(1 for i in z.infolist() if not i.is_dir() and _is_junk(i.filename))
                print("%s: %d photo(s), %d other file(s)%s" % (f, len(photos), len(others), (", %d junk file(s) ignored" % junk) if junk else ""))
                continue
            rc = rc or strip_archive(f, a, remove)
            continue
        try:
            with open(f, "rb") as fh:
                data = fh.read()
            if a.inspect:
                info = strip.inspect(data)
                found = ", ".join("%s x%d" % (strip.LABEL[c], n) for c, n in info["found"].items()) or "none"
                extra = []
                if info["trailing"]:
                    extra.append("trailing data %d bytes" % info["trailing"])
                if info["icc"]:
                    extra.append("color profile")
                print("%s: %s%s" % (f, found, ("  [" + "; ".join(extra) + "]") if extra else ""))
                continue
            out, ext, rep = strip.strip(data, level=a.level, remove=remove, keep_orientation=not a.drop_orientation,
                                        keep_icc=not a.drop_icc)
            dest = os.path.join(a.output or os.path.dirname(os.path.abspath(f)),
                                "%s.clean.%s" % (os.path.splitext(os.path.basename(f))[0], ext))
            if os.path.exists(dest) and not a.force:
                print("EXISTS   %s (use --force)" % dest, file=sys.stderr)
                rc = rc or 1
                continue
            if a.output:
                os.makedirs(a.output, exist_ok=True)
            with open(dest, "wb") as fh:
                fh.write(out)
            print("stripped %s -> %s\n         removed: %s\n         kept: %s\n         %s, %d -> %d bytes%s" % (
                f, dest, "; ".join(rep["removed"]) or "nothing", "; ".join(rep["kept"]) or "nothing",
                "lossless (pixels untouched)" if rep["lossless"] else "re-encoded", rep["bytes_in"], rep["bytes_out"],
                "" if rep["verified"] else "\n         WARNING: could not verify the output is clean: " + ", ".join(rep["leftover"])))
            for n in rep["notes"]:
                print("         note: " + n)
            if not rep["verified"]:
                rc = rc or 4
        except ValueError as e:
            print("SKIPPED  %s: %s" % (f, e), file=sys.stderr)
            rc = rc or 1
    return rc


def cmd_blacklist(a):
    """Same commands as the old `pii-blacklist`: add-stdin | add TERM... | check TERM | remove TERM | count.
    Delegates to the engine's own CLI so behaviour (and the hashed store) is identical."""
    if core.engine is None:
        raise core.UserError("pii-guard engine not importable.")
    try:
        import blacklist_cli  # lives next to the engine
    except Exception:
        raise core.UserError("blacklist_cli not found next to the engine.")
    with core.ENGINE_LOCK:
        return blacklist_cli.main([a.action] + a.terms)


def cmd_check(_):
    core.self_test()
    c = core.counts()
    print("engine      ok (%d blacklisted terms)" % c["blacklist"])
    print("self-test   ok (canary clean)")
    print("ocr         %s" % ("ok" if core.have_tesseract() else "MISSING: install tesseract + tesseract-data-eng"))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="laundromat", description="Wash PII out of text, files and images (fully local).")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("serve")
    s.add_argument("--host", default=os.environ.get("LAUNDROMAT_HOST", "127.0.0.1"))
    s.add_argument("--port", type=int, default=int(os.environ.get("LAUNDROMAT_PORT", "8765")))
    w = sub.add_parser("wash")
    w.add_argument("paths", nargs="*")
    w.add_argument("-r", "--recursive", action="store_true")
    w.add_argument("-o", "--output")
    w.add_argument("--force", action="store_true")
    w.add_argument("--strict", action="store_true", help="withhold ALL output if anything may remain (used by tools/wash)")
    st = sub.add_parser("strip", help="strip image metadata only (no OCR/faces; JPEG/PNG pixels untouched)")
    st.add_argument("paths", nargs="+")
    st.add_argument("--level", choices=["everything", "privacy", "location", "custom"], default="everything")
    st.add_argument("--remove", help="with --level custom: comma list of gps,date,camera,serial,owner,software,maker,exposure,xmp,iptc,comment,other")
    st.add_argument("--drop-orientation", action="store_true", help="bake the rotation into the pixels (re-encodes JPEG)")
    st.add_argument("--drop-icc", action="store_true", help="also remove the color profile")
    st.add_argument("--inspect", action="store_true", help="only list what metadata each file contains")
    st.add_argument("--include-other", action="store_true", help="for .zip input: also copy non-photo files UNCHANGED into the output (not cleaned)")
    st.add_argument("-r", "--recursive", action="store_true")
    st.add_argument("-o", "--output")
    st.add_argument("--force", action="store_true")
    b = sub.add_parser("blacklist", help="manage the shared hashed blacklist (replaces pii-blacklist)")
    b.add_argument("action", choices=["add-stdin", "add", "check", "remove", "count"])
    b.add_argument("terms", nargs="*")
    sub.add_parser("check")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "serve":
            return serve(a.host, a.port) or 0
        if a.cmd == "wash":
            return cmd_wash(a)
        if a.cmd == "strip":
            return cmd_strip(a)
        if a.cmd == "blacklist":
            return cmd_blacklist(a)
        if a.cmd == "check":
            return cmd_check(a)
    except core.UserError as e:
        print("laundromat: %s" % e, file=sys.stderr)
        return 2
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
