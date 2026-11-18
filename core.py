"""Laundromat core: wash text, files and images with the shared pii-guard engine.

* No network calls, ever. No API, no keys, no telemetry.
* The pii-guard engine (~/.claude/pii-guard) is the single knowledge base, shared with the
  pii-cleanse GUI and the Claude Code hooks. This module never reads its stored data.
* extra_rules.py is a thin supplement for gaps the engine misses (see that file).
* Fails closed: any engine/OCR error raises; nothing is returned half-washed.
"""
import io
import os
import re
import subprocess
import sys
import tempfile
import threading

from PIL import Image, ImageDraw, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE_DIR = os.path.expanduser(os.environ.get("LAUNDROMAT_ENGINE_DIR", "~/.claude/pii-guard"))
sys.path.insert(0, HERE)
sys.path.insert(0, ENGINE_DIR)
try:
    import engine
except Exception:
    engine = None
from extra_rules import apply_extras  # noqa: E402

MAX_PIXELS = 60_000_000
MAX_TEXT_BYTES = 8_000_000
PH_RE = re.compile(r"<[A-Z0-9_]+>")
ENGINE_LOCK = threading.Lock()
SESSION_BLOCK = []  # memory only; never written anywhere


class UserError(Exception):
    """Safe-to-show error (never contains user content)."""


class WashError(UserError):
    pass


class OcrError(UserError):
    pass


# --------------------------------------------------------------------------- text
def apply_session_block(text):
    tok = str(getattr(engine, "BLOCKED", "<BLOCKED>"))
    for t in sorted(list(SESSION_BLOCK), key=len, reverse=True):
        text = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(t), lambda m: tok, text, flags=re.I)
    return text


def sanitize_info(text):
    """-> (washed_text, info). info['withheld'] means the engine won't vouch for the output."""
    if engine is None:
        raise WashError("pii-guard engine not importable (looked in %s)." % ENGINE_DIR.replace(os.path.expanduser("~"), "~"))
    text = text.replace("\x00", "")
    if not text.strip():
        return text, {"withheld": False, "why": "", "secret_hits": 0, "blacklist_hits": 0}
    try:
        with ENGINE_LOCK:
            out, info = engine.cleanse_text(text)
    except Exception:
        raise WashError("Engine error; nothing was returned.")
    if info.get("withheld"):
        return out, info
    out = apply_extras(out, list(getattr(engine, "SESSION_ALLOW", [])))
    return apply_session_block(out), info  # block wins over allow


def wash_text(text):
    """Strict: raises if the engine withholds."""
    out, info = sanitize_info(text)
    if info.get("withheld"):
        raise WashError("Withheld: may still contain PII (%s)." % (info.get("why") or "unspecified"))
    return out


def batch_wash(items):
    res = []
    for i in items:
        out, info = sanitize_info(i)
        res.append("<WITHHELD>" if info.get("withheld") else out)
    return res


def redactions(raw, out):
    return max(0, len(PH_RE.findall(out)) - len(PH_RE.findall(raw)))


# ---- knowledge base actions (engine stores salted hashes only; nothing can be listed back)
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


def allow_add(term):
    t = str(term).strip()
    if not t or re.search(r"\s", t):
        raise UserError("Select text on a single line with no spaces.")
    with ENGINE_LOCK:
        if t not in engine.SESSION_ALLOW:
            engine.SESSION_ALLOW.append(t)
        return len(engine.SESSION_ALLOW)


def allow_reset():
    with ENGINE_LOCK:
        engine.SESSION_ALLOW.clear()


def block_add(term):
    t = " ".join(str(term).split())
    if not 2 <= len(t) <= 200:
        raise UserError("Select 2-200 characters.")
    with ENGINE_LOCK:
        if t.lower() not in [x.lower() for x in SESSION_BLOCK]:
            SESSION_BLOCK.append(t)
        return len(SESSION_BLOCK)


def block_reset():
    with ENGINE_LOCK:
        SESSION_BLOCK.clear()


def counts():
    return {"blacklist": engine.blacklist_count() if engine else 0,
            "session_blocks": len(SESSION_BLOCK),
            "session_allows": len(engine.SESSION_ALLOW) if engine else 0,
            "blocked_token": str(getattr(engine, "BLOCKED", "<BLOCKED>"))}


def self_test():
    out = wash_text("mail jane.doe@example.com ip 192.168.77.5 pw=hunter2secret ssn 123-98-3550 "
                    "tel (555) 123-4567 card 4111 1111 1111 1111 Name: Pete Smith")
    for leaked in ("jane.doe", "192.168.77.5", "hunter2secret", "123-98-3550", "123-4567", "4111 1111", "Pete"):
        if leaked in out:
            raise WashError("Self-test leaked %r; refusing to run." % leaked)


# --------------------------------------------------------------------------- images
_TESS = None


def _ocr_canary():
    """Render known text, OCR it back. A listed language is NOT proof OCR works (the AppImage once shipped
    without tesseract's config files and silently returned nothing)."""
    try:
        from PIL import ImageFont
        im = Image.new("RGB", (560, 120), "white")
        ImageDraw.Draw(im).text((16, 28), "LAUNDROMAT 4711", fill="black", font=ImageFont.load_default(size=48))
        words = _parse_tsv(_tesseract_tsv(im, 7), 1)
        return any("LAUNDROMAT" in w["text"].upper() for w in words)
    except Exception:
        return False


def have_tesseract():
    global _TESS
    if _TESS is None:
        try:
            p = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=15)
            _TESS = p.returncode == 0 and "eng" in p.stdout.split() and _ocr_canary()
        except Exception:
            _TESS = False
    return _TESS


def load_clean_image(data):
    """Decode, apply EXIF orientation, flatten alpha, rebuild without ANY metadata. None if not an image."""
    try:
        im = Image.open(io.BytesIO(data))
        if im.width * im.height > MAX_PIXELS:
            raise UserError("Image is too large.")
        im.load()
    except UserError:
        raise
    except Exception:
        return None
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
            p = subprocess.run(["tesseract", path, "stdout", "--psm", str(psm), "-c", "tessedit_create_tsv=1"],
                               capture_output=True, text=True, timeout=120)
        except Exception as e:
            raise OcrError("OCR failed (%s)." % type(e).__name__)
    if p.returncode != 0:
        raise OcrError("OCR failed (exit %d)." % p.returncode)
    err = (p.stderr or "").lower()
    if "can't open" in err or "failed loading" in err or "couldn't load" in err or not p.stdout.startswith("level"):
        raise OcrError("OCR engine is misconfigured (missing data files); refusing to treat the image as clean.")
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
            l, t, w, h = int(c[6]), int(c[7]), int(c[8]), int(c[9])
            conf = float(c[10])
        except ValueError:
            continue
        words.append({"key": (c[2], c[3], c[4]), "text": text, "conf": conf,
                      "box": (l / scale, t / scale, (l + w) / scale, (t + h) / scale)})
    return words


def ocr_boxes(img):
    """-> (boxes, stats). Three OCR passes: normal, inverted (dark mode), sparse."""
    scale = 2 if max(img.size) < 1600 else 1
    base = img.resize((img.width * scale, img.height * scale), Image.LANCZOS) if scale > 1 else img
    boxes, total, low = [], 0, 0
    for variant, psm in ((base, 3), (ImageOps.invert(base), 3), (base, 11)):
        words = _parse_tsv(_tesseract_tsv(variant, psm), scale)
        total += len(words)
        low += sum(1 for w in words if w["conf"] < 50)
        lines = {}
        for w in words:
            lines.setdefault(w["key"], []).append(w)
        ll = list(lines.values())
        lt = [" ".join(w["text"] for w in ws) for ws in ll]
        for ws, orig, san in zip(ll, lt, batch_wash(lt)):
            if san.strip() != orig.strip():
                boxes.append((min(w["box"][0] for w in ws), min(w["box"][1] for w in ws),
                              max(w["box"][2] for w in ws), max(w["box"][3] for w in ws)))
        for w, san in zip(words, batch_wash([w["text"] for w in words])):
            if san.strip() != w["text"].strip():
                boxes.append(w["box"])
    return boxes, {"words": total, "low_conf": low}


def paint(img, boxes, pad_ratio=0.25):
    d = ImageDraw.Draw(img)
    for x0, y0, x1, y1 in boxes:
        pad = max(3, (y1 - y0) * pad_ratio)
        d.rectangle([x0 - pad, y0 - pad, x1 + pad, y1 + pad], fill=(0, 0, 0))


def png_bytes(img):
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def wash_image(data):
    """-> dict(img, auto_boxes, warn) or None if data isn't an image. Full resolution is kept."""
    img = load_clean_image(data)
    if img is None:
        return None
    if not have_tesseract():
        raise OcrError("tesseract with English data is required for images (fail-safe: refusing).")
    boxes, st = ocr_boxes(img)
    paint(img, boxes)
    warn = []
    if st["words"] == 0:
        warn.append("No text detected, so nothing could be checked automatically.")
    if st["low_conf"]:
        warn.append("%d low-confidence OCR words: some text may be unreadable to the washer." % st["low_conf"])
    warn.append("Faces, handwriting, logos and non-text identifiers are NOT detected. Draw boxes over them.")
    return {"img": img, "auto_boxes": len(boxes), "warn": warn}


# --------------------------------------------------------------------------- files (CLI)
def looks_like_text(data):
    if len(data) > MAX_TEXT_BYTES or b"\x00" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def wash_bytes(data):
    """-> (kind, out_bytes, info). kind is 'text' or 'image'. Raises UserError if unsupported."""
    txt = looks_like_text(data)
    if txt is not None:
        out, info = sanitize_info(txt)
        return "text", out.encode("utf-8"), dict(info, redactions=redactions(txt, out))
    res = wash_image(data)
    if res is None:
        raise UserError("Unsupported file type (text and images only).")
    return "image", png_bytes(res["img"]), {"withheld": False, "why": "", "redactions": res["auto_boxes"],
                                            "warn": res["warn"]}
