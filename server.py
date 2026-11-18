#!/usr/bin/env python3
"""safe-chat: a local chat UI that sanitizes EVERYTHING before it reaches the model.

Design rules
  * Single knowledge set: all text goes through the shared sanitizer
    (~/.claude/pii-sanitizer/sanitize.py) used by the other PII tools.
    This app never copies or edits that rule set. EXTRA_RULES below is only a
    thin generic-secrets safety net on top (upstream it into the core when you can).
  * Fail closed: any sanitizer/OCR error => nothing is sent.
  * Two-step: /api/prepare produces the sanitized payload (stored server-side,
    raw input is never stored); /api/send can only send that prepared payload
    after the user has reviewed it (and acked every image).
  * Binds to 127.0.0.1 only, per-run token, Host-header check (anti DNS-rebinding).
  * No request metadata about the user is sent: generic User-Agent, no cwd/env/email.
"""
import base64
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image, ImageDraw, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = "127.0.0.1"
PORT = int(os.environ.get("SAFECHAT_PORT", "8765"))
MODEL = os.environ.get("SAFECHAT_MODEL", "claude-sonnet-5-5")
KEY_FILE = os.path.expanduser("~/.config/safe-chat/api_key")
DRYRUN = os.environ.get("SAFECHAT_DRYRUN") == "1"
MAX_BODY = 60 * 1024 * 1024
MAX_TEXT_FILE = 200_000
MAX_PIXELS = 60_000_000
SEND_LONG_SIDE = 1568
TOKEN = secrets.token_urlsafe(24)

SYSTEM_PROMPT = (
    "Everything the user sends is passed through an automatic PII redactor before you see it. "
    "Placeholders such as <EMAIL>, <IPV4>, <SECRET>, <USER> and black rectangles in images are "
    "intentional redactions. Never ask the user to reveal the original values; work with the "
    "placeholders. If a task truly needs the hidden data, say so and suggest a command the user "
    "can run locally and review before pasting."
)


class UserError(Exception):
    """Safe-to-show error."""


class SanitizerError(UserError):
    pass


# --------------------------------------------------------------------------- text
# Shared core: the pii-guard engine, the same module the Claude Code hooks and the pii-cleanse GUI use.
# Its rules, hashed blacklist and allow-list live there; this app never copies or reads them.
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.expanduser("~/.claude/pii-guard"))
try:
    import engine
except Exception:
    engine = None
from extra_rules import apply_extras  # noqa: E402  (supplement for gaps; see that file)

ENGINE_LOCK = threading.Lock()
SESSION_BLOCK = []  # terms blocked for this server run only: memory only, never written to disk


def apply_session_block(text):
    tok = str(getattr(engine, "BLOCKED", "<BLOCKED>"))
    for t in sorted(list(SESSION_BLOCK), key=len, reverse=True):
        text = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(t), lambda m: tok, text, flags=re.I)
    return text

PH_RE = re.compile(r"<[A-Z0-9_]+>")


def sanitize_info(text):
    """-> (text, info). info['withheld'] True means the engine refuses to vouch for the output."""
    if engine is None:
        raise SanitizerError("pii-guard engine is not available. Nothing was sent.")
    text = text.replace("\x00", "")
    if not text.strip():
        return text, {"withheld": False, "why": "", "secret_hits": 0, "blacklist_hits": 0}
    try:
        with ENGINE_LOCK:
            out, info = engine.cleanse_text(text)
    except Exception:  # never include content in the message
        raise SanitizerError("Sanitizer error. Nothing was sent.")
    if info.get("withheld"):
        return out, info
    out = apply_extras(out, list(getattr(engine, "SESSION_ALLOW", [])))
    return apply_session_block(out), info  # block wins over allow


def sanitize(text):
    out, info = sanitize_info(text)
    if info.get("withheld"):
        raise SanitizerError("Withheld: this may still contain PII (%s). Nothing was sent. "
                             "Add the term to the blacklist or edit the text." % (info.get("why") or "unspecified"))
    return out


def batch_sanitize(items):
    """Per-item sanitize for OCR lines/words. A withheld item counts as changed (gets blacked out)."""
    res = []
    for i in items:
        out, info = sanitize_info(i)
        res.append("<WITHHELD>" if info.get("withheld") else out)
    return res


def count_redactions(text):
    return len(PH_RE.findall(text))


def bl_add_many(terms):
    tally = {"added": 0, "exists": 0}
    rejected = 0
    with ENGINE_LOCK:
        for t in terms:
            t = str(t)
            if not t.strip():
                continue
            r = engine.blacklist_add(t)
            if r in tally:
                tally[r] += 1
            else:
                rejected += 1
        n = engine.blacklist_count()
    return dict(tally, rejected=rejected, count=n)


def startup_canary():
    out = sanitize("mail jane.doe@example.com ip 192.168.77.5 pw=hunter2secret ssn 123-98-3550 "
                   "tel (555) 123-4567 card 4111 1111 1111 1111 Name: Pete Smith")
    for leaked in ("jane.doe", "192.168.77.5", "hunter2secret", "123-98-3550", "123-4567",
                   "4111 1111", "Pete"):
        if leaked in out:
            raise SanitizerError("Canary leaked %r; refusing to start." % leaked)


# --------------------------------------------------------------------------- images
class OcrError(UserError):
    pass


def have_tesseract():
    try:
        subprocess.run(["tesseract", "--version"], capture_output=True, timeout=10)
        return True
    except Exception:
        return False


def load_clean_image(data):
    """Decode, apply EXIF orientation, flatten alpha, rebuild without ANY metadata."""
    try:
        im = Image.open(io.BytesIO(data))
        if im.width * im.height > MAX_PIXELS:
            raise UserError("Image is too large.")
        im.load()
    except UserError:
        raise
    except Exception:
        return None  # not an image
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[3])
        im = bg
    else:
        im = im.convert("RGB")
    clean = Image.new("RGB", im.size)
    clean.paste(im)
    return clean


def _tesseract_tsv(img, psm):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "i.png")
        img.save(path)
        try:
            p = subprocess.run(["tesseract", path, "stdout", "--psm", str(psm), "tsv"],
                               capture_output=True, text=True, timeout=120)
        except Exception as e:
            raise OcrError("OCR failed (%s)." % type(e).__name__)
    if p.returncode != 0:
        raise OcrError("OCR failed (exit %d)." % p.returncode)
    return p.stdout


def _parse_tsv(tsv, scale):
    words = []
    for row in tsv.splitlines()[1:]:
        c = row.split("\t")
        if len(c) < 12 or c[0] != "5":
            continue
        text = c[11].strip()
        if not text:
            continue
        try:
            l, t, w, h = (int(c[6]), int(c[7]), int(c[8]), int(c[9]))
            conf = float(c[10])
        except ValueError:
            continue
        words.append({"key": (c[2], c[3], c[4]), "text": text, "conf": conf,
                      "box": (l / scale, t / scale, (l + w) / scale, (t + h) / scale)})
    return words


def ocr_redaction_boxes(img):
    """Return (boxes in img coords, stats). Multiple OCR passes (normal, inverted, sparse)."""
    scale = 2 if max(img.size) < 1600 else 1
    base = img.resize((img.width * scale, img.height * scale), Image.LANCZOS) if scale > 1 else img
    passes = [(base, 3), (ImageOps.invert(base), 3), (base, 11)]
    boxes, total_words, low_conf = [], 0, 0
    for variant, psm in passes:
        words = _parse_tsv(_tesseract_tsv(variant, psm), scale)
        total_words += len(words)
        low_conf += sum(1 for w in words if w["conf"] < 50)
        lines = {}
        for w in words:
            lines.setdefault(w["key"], []).append(w)
        line_list = list(lines.values())
        line_texts = [" ".join(w["text"] for w in ws) for ws in line_list]
        for ws, orig, san in zip(line_list, line_texts, batch_sanitize(line_texts)):
            if san.strip() != orig.strip():
                boxes.append((min(w["box"][0] for w in ws), min(w["box"][1] for w in ws),
                              max(w["box"][2] for w in ws), max(w["box"][3] for w in ws)))
        for w, san in zip(words, batch_sanitize([w["text"] for w in words])):
            if san.strip() != w["text"].strip():
                boxes.append(w["box"])
    return boxes, {"words": total_words, "low_conf": low_conf}


def paint(img, boxes, pad_ratio=0.25):
    d = ImageDraw.Draw(img)
    for x0, y0, x1, y1 in boxes:
        pad = max(3, (y1 - y0) * pad_ratio)
        d.rectangle([x0 - pad, y0 - pad, x1 + pad, y1 + pad], fill=(0, 0, 0))


def png_b64(img):
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    if buf.tell() > 4_500_000:  # API image limit safety
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        return base64.b64encode(buf.getvalue()).decode(), "image/jpeg"
    return base64.b64encode(buf.getvalue()).decode(), "image/png"


def prepare_image(data, tess_ok):
    orig = load_clean_image(data)
    if orig is None:
        return None
    if not tess_ok:
        raise UserError("tesseract is not installed; images are blocked (fail-safe).")
    boxes, stats = ocr_redaction_boxes(orig)
    f = min(1.0, SEND_LONG_SIDE / max(orig.size))
    send = orig.resize((max(1, round(orig.width * f)), max(1, round(orig.height * f))), Image.LANCZOS) if f < 1 else orig
    paint(send, [(a * f, b * f, c * f, d * f) for a, b, c, d in boxes])
    warn = []
    if stats["words"] == 0:
        warn.append("No text detected, so nothing could be checked automatically.")
    if stats["low_conf"]:
        warn.append("%d low-confidence OCR words: some text may be unreadable to the redactor." % stats["low_conf"])
    warn.append("Faces, handwriting, logos and non-text identifiers are NOT detected. Draw boxes over them.")
    return {"img": send, "auto_boxes": len(boxes), "warn": warn}


# --------------------------------------------------------------------------- prepare / send
PREP = {}
PREP_LOCK = threading.Lock()
HISTORY = []
HISTORY_LOCK = threading.Lock()


def prepare(payload):
    raw_text = str(payload.get("text", ""))
    files = payload.get("files", [])
    if not isinstance(files, list) or len(files) > 12:
        raise UserError("Too many attachments (max 12).")
    parts, images, previews, file_infos = [], [], [], []
    tess_ok = have_tesseract()
    if raw_text.strip():
        parts.append(sanitize(raw_text))
    for f in files:
        try:
            data = base64.b64decode(f.get("data", ""), validate=False)
        except Exception:
            raise UserError("Attachment could not be decoded.")
        res = prepare_image(data, tess_ok)
        if res is not None:
            n = len(images) + 1
            images.append(res["img"])
            b64, _ = png_b64(res["img"])
            previews.append({"name": "image-%d" % n, "b64": b64, "w": res["img"].width,
                             "h": res["img"].height, "auto_boxes": res["auto_boxes"], "warn": res["warn"]})
            continue
        if len(data) > MAX_TEXT_FILE:
            raise UserError("Text file too large (max %d KB)." % (MAX_TEXT_FILE // 1000))
        try:
            txt = data.decode("utf-8")
        except UnicodeDecodeError:
            raise UserError("Only images and UTF-8 text files are supported.")
        if "\x00" in txt:
            raise UserError("Only images and UTF-8 text files are supported.")
        n = len(file_infos) + 1
        ext = os.path.splitext(str(f.get("name", "")))[1].lower()
        ext = ext if re.fullmatch(r"\.[a-z0-9]{1,5}", ext) else ".txt"
        san = sanitize(txt)
        parts.append('<file name="file-%d%s">\n%s\n</file>' % (n, ext, san))
        file_infos.append({"name": "file-%d%s" % (n, ext), "chars": len(san)})
    text = "\n\n".join(parts)
    if not text.strip() and not images:
        raise UserError("Nothing to send.")
    pid = secrets.token_urlsafe(12)
    with PREP_LOCK:
        if len(PREP) > 20:
            PREP.pop(next(iter(PREP)))
        PREP[pid] = {"text": text, "images": images, "t": time.time()}
    return {"id": pid, "text": text, "redactions": count_redactions(text),
            "images": previews, "files": file_infos}


def get_key():
    k = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not k and os.path.exists(KEY_FILE):
        with open(KEY_FILE) as fh:
            k = fh.read().strip()
    return k


def call_api(messages):
    key = get_key()
    if not key:
        raise UserError("No API key. Put it in ~/.config/safe-chat/api_key (chmod 600) or set ANTHROPIC_API_KEY.")
    body = json.dumps({"model": MODEL, "max_tokens": 8192, "system": SYSTEM_PROMPT,
                       "messages": messages}).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=body, method="POST",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json", "user-agent": "safe-chat/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        raise UserError("API error %d: %s" % (e.code, e.read().decode("utf-8", "replace")[:400]))
    except Exception as e:
        raise UserError("Network error (%s)." % type(e).__name__)
    return "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text"), d.get("usage", {})


def send(payload):
    pid = payload.get("id")
    with PREP_LOCK:
        prep = PREP.pop(pid, None)
    if not prep:
        raise UserError("Prepared message expired. Review again.")
    acks = payload.get("ack", [])
    manual = payload.get("boxes", [])
    imgs = prep["images"]
    if len(acks) != len(imgs) or not all(a is True for a in acks):
        raise UserError("Every image must be reviewed and approved before sending.")
    blocks, thumbs = [], []
    for i, im in enumerate(imgs):
        im = im.copy()
        mb = manual[i] if i < len(manual) and isinstance(manual[i], list) else []
        clean = []
        for b in mb:
            try:
                x, y, w, h = (float(v) for v in b)
            except Exception:
                continue
            clean.append((x, y, x + w, y + h))
        paint(im, clean, pad_ratio=0)
        b64, mt = png_b64(im)
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": mt, "data": b64}})
        thumbs.append(b64)
    blocks.append({"type": "text", "text": prep["text"] if prep["text"].strip() else "(image only)"})
    with HISTORY_LOCK:
        messages = HISTORY + [{"role": "user", "content": blocks}]
        if DRYRUN:
            shown = json.loads(json.dumps(messages))
            for m in shown:
                if isinstance(m["content"], list):
                    for b in m["content"]:
                        if b.get("type") == "image":
                            b["source"]["data"] = "<%d base64 chars>" % len(b["source"]["data"])
            reply, usage = "[DRY RUN - exact payload that would be sent]\n" + json.dumps(shown, indent=2), {}
        else:
            reply, usage = call_api(messages)
        HISTORY.append({"role": "user", "content": blocks})
        HISTORY.append({"role": "assistant", "content": reply or "(empty)"})
    return {"reply": reply, "usage": usage, "sent_text": prep["text"], "sent_images": thumbs}


# --------------------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    server_version = "safe-chat"

    def log_message(self, *a):  # never log anything
        pass

    def _host_ok(self):
        return self.headers.get("Host", "") in ("%s:%d" % (HOST, PORT), "localhost:%d" % PORT)

    def _json(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._host_ok():
            return self._json({"error": "bad host"}, 403)
        if self.path == "/":
            with open(os.path.join(HERE, "index.html"), "rb") as fh:
                page = fh.read().replace(b"__TOKEN__", TOKEN.encode())
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "img-src data:; connect-src 'self'")
            self.end_headers()
            self.wfile.write(page)
        elif self.path == "/api/status":
            if self.headers.get("X-SafeChat-Token") != TOKEN:
                return self._json({"error": "bad token"}, 403)
            self._json({"model": MODEL, "key": bool(get_key()), "dryrun": DRYRUN, "ocr": have_tesseract(),
                        "turns": len(HISTORY) // 2,
                        "blacklist": engine.blacklist_count(), "session_blocks": len(SESSION_BLOCK),
                        "session_allows": len(engine.SESSION_ALLOW), "blocked": str(engine.BLOCKED)})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._host_ok() or self.headers.get("X-SafeChat-Token") != TOKEN:
            return self._json({"error": "forbidden"}, 403)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > MAX_BODY:
                return self._json({"error": "Request too large."}, 413)
            payload = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/api/prepare":
                return self._json(prepare(payload))
            if self.path == "/api/send":
                return self._json(send(payload))
            if self.path == "/api/preview":  # live text-only sanitize; nothing stored or sent
                raw = str(payload.get("text", ""))
                out, info = sanitize_info(raw)
                n = max(0, count_redactions(out) - count_redactions(raw))
                return self._json({"text": out, "withheld": bool(info.get("withheld")), "why": info.get("why", ""),
                                   "redactions": n, "secret_hits": info.get("secret_hits", 0),
                                   "blacklist_hits": info.get("blacklist_hits", 0)})
            if self.path == "/api/blacklist/add":  # selection or multi-line terms; engine stores salted hashes only
                return self._json(bl_add_many(payload.get("terms", [])))
            if self.path == "/api/allow":  # this server session only; not saved
                t = str(payload.get("term", "")).strip()
                if not t or " " in t or "\n" in t:
                    raise UserError("Select text on a single line with no spaces.")
                with ENGINE_LOCK:
                    if t not in engine.SESSION_ALLOW:
                        engine.SESSION_ALLOW.append(t)
                    return self._json({"allowed": len(engine.SESSION_ALLOW)})
            if self.path == "/api/block":  # this server session only; not saved, not hashed to disk
                t = " ".join(str(payload.get("term", "")).split())
                if not 2 <= len(t) <= 200:
                    raise UserError("Select 2-200 characters.")
                with ENGINE_LOCK:
                    if t.lower() not in [x.lower() for x in SESSION_BLOCK]:
                        SESSION_BLOCK.append(t)
                    return self._json({"blocked": len(SESSION_BLOCK)})
            if self.path == "/api/block/reset":
                with ENGINE_LOCK:
                    SESSION_BLOCK.clear()
                return self._json({"blocked": 0})
            if self.path == "/api/allow/reset":
                with ENGINE_LOCK:
                    engine.SESSION_ALLOW.clear()
                return self._json({"allowed": 0})
            return self._json({"error": "not found"}, 404)
        except UserError as e:
            return self._json({"error": str(e)}, 400)
        except Exception as e:  # do not leak content in errors
            return self._json({"error": "Internal error (%s). Nothing was sent." % type(e).__name__}, 500)


def main():
    if engine is None:
        sys.exit("pii-guard engine not importable - refusing to start.")
    startup_canary()
    print("safe-chat: sanitizer canary OK%s" % (" | DRY RUN (nothing leaves this machine)" if DRYRUN else ""))
    print("safe-chat: open http://%s:%d/" % (HOST, PORT))
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
