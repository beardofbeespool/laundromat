"""Laundromat core: wash text, files and images with the shared pii-guard engine.

* No network calls, ever. No API, no keys, no telemetry.
* The pii-guard engine (~/.claude/pii-guard) is the single knowledge base, shared with the
  pii-cleanse GUI and the Claude Code hooks. This module never reads its stored data.
* extra_rules.py is a thin supplement for gaps the engine misses (see that file).
* Fails closed: any engine/OCR error raises; nothing is returned half-washed.
"""
import difflib
import hashlib
import io
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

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
MAX_TEXT_BYTES = 64_000_000          # the window's live view (about 1.5 s of engine time per MB)
MAX_CLI_TEXT_BYTES = 2_000_000_000   # `laundromat wash FILE`: no practical limit
PH_RE = re.compile(r"<[A-Z0-9_]+>")
ENGINE_LOCK = threading.Lock()
SESSION_BLOCK = []  # memory only; never written anywhere
SESSION_LABEL = {}  # lower-case term -> placeholder label for it (NAME -> <NAME>); no entry = the engine's <BLOCKED>. Memory only.
STRICT = False      # True (CLI --strict, tools/wash): a suspected leftover withholds ALL output. False: best effort + a warning.


class UserError(Exception):
    """Safe-to-show error (never contains user content)."""


class WashError(UserError):
    pass


class OcrError(UserError):
    pass


# --------------------------------------------------------------------------- text
def norm_label(label):
    """'street name' -> 'STREET_NAME' (what the placeholder <...> may contain); '' = the default <BLOCKED>."""
    lab = re.sub(r"[^A-Za-z0-9_]+", "_", str(label or "")).strip("_").upper()[:24]
    if lab and not lab[0].isalpha():
        lab = "X_" + lab
    return lab


def apply_session_block(text):
    tok = str(getattr(engine, "BLOCKED", "<BLOCKED>"))
    for t in sorted(list(SESSION_BLOCK), key=len, reverse=True):
        lab = SESSION_LABEL.get(t.lower())
        rep = "<%s>" % lab if lab else tok
        text = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(t), lambda m: rep, text, flags=re.I)
    return text


def sanitize_info(text, strict=None, manual=False):
    """-> (washed_text, info). Big texts are washed in parallel chunks (see _parallel_info); the result is the same as one pass.
    manual=True ("redact nothing"): the engine is NOT run; only the user's own selection redactions (session block list) apply."""
    if manual:
        return apply_session_block(text.replace("\x00", "")), {"withheld": False, "flagged": False, "why": "", "manual": True}
    if strict is None:
        strict = STRICT
    if len(text) >= PARALLEL_MIN and engine is not None and os.environ.get("LAUNDROMAT_NO_PARALLEL") != "1":
        try:
            return _parallel_info(text, strict)
        except _NoParallel:
            pass
    return _sanitize_one(text, strict)


def _sanitize_one(text, strict=None):
    """-> (washed_text, info), one engine pass.
    info['withheld']: nothing usable (engine error, or strict mode with a suspected leftover); text is a marker.
    info['flagged']:  best effort. The text IS redacted but the engine suspects something remained (info['why']): show it WITH a warning."""
    if strict is None:
        strict = STRICT
    if engine is None:
        raise WashError("pii-guard engine not importable (looked in %s)." % ENGINE_DIR.replace(os.path.expanduser("~"), "~"))
    text = text.replace("\x00", "")
    if not text.strip():
        return text, {"withheld": False, "why": "", "secret_hits": 0, "blacklist_hits": 0}
    try:
        with ENGINE_LOCK:
            try:
                out, info = engine.cleanse_text(text, best_effort=not strict)
            except TypeError:  # an engine without best_effort support: strict behaviour
                out, info = engine.cleanse_text(text)
    except Exception:
        raise WashError("Engine error; nothing was returned.")
    info = dict(info, flagged=False)
    if info.get("withheld"):
        if strict or out.startswith("[output withheld:"):
            return out, info  # marker only: nothing usable
        info.update(withheld=False, flagged=True)  # best effort: usable text plus a warning
    out = apply_extras(out, list(getattr(engine, "SESSION_ALLOW", [])))
    return apply_session_block(out), info  # block wins over allow


# ---- parallel washing of big texts ------------------------------------------------------------------------------------------
# The engine costs ~1 s per MB on one core. Big texts are cut into chunks at SAFE record boundaries and washed by worker processes
# (`laundromat.py _chunk`, same engine, same session allow/block lists), then joined. A cut is never placed inside anything a rule can
# match across lines (the engine's own multi-line patterns: PEM keys, Docker "Binds" lists, k8s hostPath) nor where the next line looks
# like a continuation (indented, closing bracket) or the previous line opens one (ends with : [ { ( , \\ = | >). After joining, the
# engine's leftover check runs once more over the WHOLE output.
PARALLEL_MIN = 1_000_000
_CHUNK_MIN = 400_000
_CHUNK_MAX = 4_000_000   # the base sanitizer has a 60 s timeout per call; keep every chunk far below it
_OPENERS = tuple(":[{(,\\=|>")


class _NoParallel(Exception):
    pass


def _forbidden_spans(text):
    spans = []
    for name in ("_PEM", "_DOCKER_BINDS", "_K8S_HOSTPATH"):
        rx = getattr(engine, name, None)
        if rx is not None:
            spans += [(m.start(), m.end()) for m in rx.finditer(text)]
    # an unterminated PEM block: nothing after its BEGIN may be cut
    for m in re.finditer(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", text):
        if not any(s <= m.start() < e for s, e in spans):
            spans.append((m.start(), len(text)))
    return sorted(spans)


def _safe_cut(text, j, spans):
    """Is the newline at index j a safe place to cut?"""
    if any(s <= j < e for s, e in spans):
        return False
    prev_start = text.rfind("\n", 0, j) + 1
    prev = text[prev_start:j].rstrip()
    nxt = text[j + 1:j + 2]
    if not nxt or nxt in " \t)]},\n":
        return not prev and nxt == "\n"    # a blank line followed by another blank line is fine; indented/closing lines are not
    if prev and (prev.endswith(_OPENERS) or prev.startswith("-----BEGIN")):
        return False
    return True


def split_safe(text, target):
    """Cut text at safe newlines into pieces of about `target` chars. "\\n".join(pieces) == text."""
    spans = _forbidden_spans(text)
    pieces, pos, n = [], 0, len(text)
    while n - pos > target * 1.5:
        j = text.find("\n", pos + target)
        cut = -1
        while j != -1 and j < n - 1:
            if _safe_cut(text, j, spans):
                cut = j
                break
            j = text.find("\n", j + 1)
        if cut < 0:
            break
        pieces.append(text[pos:cut])
        pos = cut + 1
    pieces.append(text[pos:])
    return pieces


def _worker_cmd():
    return [sys.executable, "-I", os.path.join(HERE, "laundromat.py"), "_chunk"]


def wash_chunk_payload(p):
    """Runs INSIDE a worker: wash one chunk with the parent's session lists. -> dict for JSON."""
    allow = [str(a) for a in p.get("allow", [])]
    if engine is not None and hasattr(engine, "SESSION_ALLOW"):
        engine.SESSION_ALLOW[:] = allow
    SESSION_BLOCK[:] = [str(b) for b in p.get("block", [])]
    SESSION_LABEL.clear()
    SESSION_LABEL.update({str(k): str(v) for k, v in p.get("labels", {}).items()})
    out, info = _sanitize_one(p["text"], bool(p.get("strict")))
    return {"text": out, "info": info}


def _parallel_info(text, strict):
    import concurrent.futures
    import subprocess
    ncpu = os.cpu_count() or 2
    workers = max(2, min(16, ncpu - 1))
    target = min(_CHUNK_MAX, max(_CHUNK_MIN, -(-len(text) // workers)))
    pieces = split_safe(text.replace("\x00", ""), target)
    if len(pieces) < 2:
        raise _NoParallel()
    allow = sorted(getattr(engine, "SESSION_ALLOW", []), key=len, reverse=True)
    payload = {"allow": allow, "block": list(SESSION_BLOCK), "labels": dict(SESSION_LABEL), "strict": bool(strict)}

    def run(piece):
        data = json.dumps(dict(payload, text=piece)).encode("utf-8")
        try:
            pr = subprocess.run(_worker_cmd(), input=data, capture_output=True, timeout=600)
        except (OSError, subprocess.SubprocessError):
            raise _NoParallel()
        if pr.returncode != 0:
            raise WashError("Engine error in a parallel worker; nothing was returned.")
        return json.loads(pr.stdout.decode("utf-8"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(workers, len(pieces))) as ex:
        res = list(ex.map(run, pieces))
    info = {"withheld": False, "flagged": False, "why": "", "chunks": len(pieces)}
    whys = []
    for r in res:
        ci = r["info"]
        for k, v in ci.items():
            if k.endswith("_hits") and isinstance(v, int):
                info[k] = info.get(k, 0) + v
        if ci.get("withheld"):  # a marker instead of text: never hand out a partial result
            return r["text"], dict(info, withheld=True, why=ci.get("why") or "withheld")
        if ci.get("flagged") and ci.get("why") and ci["why"] not in whys:
            whys.append(ci["why"])
    out = "\n".join(r["text"] for r in res)
    # the engine's leftover check once more over the whole output (allowed terms masked, exactly as the engine does)
    chk = out
    for i, a in enumerate(allow):
        chk = chk.replace(a, "ZZALLOW%dZZ" % i)
    try:
        with ENGINE_LOCK:
            found = engine.residual_findings(chk) if hasattr(engine, "residual_findings") else []
    except Exception:
        raise WashError("Engine error; nothing was returned.")
    if found:
        w = "possible PII remained (" + ", ".join(found) + ")"
        if w not in whys:
            whys.append(w)
    if whys:
        if strict:
            marker = engine.withheld(whys[0]) if hasattr(engine, "withheld") else "[output withheld: %s]\n" % whys[0]
            return marker, dict(info, withheld=True, why="; ".join(whys))
        info.update(flagged=True, why="; ".join(whys))
    return out, info


def wash_text(text):
    """Strict: raises if the engine withholds or flags anything (used by the self-test)."""
    out, info = sanitize_info(text, strict=True)
    if info.get("withheld"):
        raise WashError("Withheld: may still contain PII (%s)." % (info.get("why") or "unspecified"))
    return out


def _wash_each(items):
    res = []
    for i in items:
        out, info = sanitize_info(i)
        res.append("<WITHHELD>" if info.get("withheld") else out)
    return res


_BATCH_TAG = re.compile(r"^LMX(\d+)LMX (.*)$")


def batch_wash(items):
    """Wash many single-line items with ONE engine call (the engine costs ~50 ms per call). Each item is tagged with a
    marker so results map back. Fail-safe: if the engine withholds the batch we fall back to one call per item, and an item
    whose marker line vanished (dropped by a rule) is returned as <WITHHELD>, i.e. treated as flagged."""
    if not items:
        return []
    uniq = list(dict.fromkeys(items))
    # a separator line after every item absorbs rules that match across a newline (e.g. `token:` + next line's word)
    out, info = sanitize_info("\n".join("LMX%dLMX %s\nLMXSEPLMX" % (i, t) for i, t in enumerate(uniq)))
    if info.get("withheld"):
        got = dict(zip(uniq, _wash_each(uniq)))
    else:
        by_idx = {}
        for ln in out.split("\n"):
            m = _BATCH_TAG.match(ln)
            if m:
                by_idx[int(m.group(1))] = m.group(2)
        got = {t: by_idx.get(i, "<WITHHELD>") for i, t in enumerate(uniq)}
    return [got[t] for t in items]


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


def block_add(term, label=None):
    """Redact every occurrence of term (whole word, any case) for this session, as <LABEL> (default <BLOCKED>). Re-adding changes the label."""
    t = " ".join(str(term).split())
    if not 2 <= len(t) <= 200:
        raise UserError("Select 2-200 characters.")
    lab = norm_label(label)
    with ENGINE_LOCK:
        if t.lower() not in [x.lower() for x in SESSION_BLOCK]:
            SESSION_BLOCK.append(t)
        if lab:
            SESSION_LABEL[t.lower()] = lab
        else:
            SESSION_LABEL.pop(t.lower(), None)
        return len(SESSION_BLOCK)


def block_list():
    with ENGINE_LOCK:
        tok = str(getattr(engine, "BLOCKED", "<BLOCKED>")).strip("<>")
        return [{"term": t, "label": SESSION_LABEL.get(t.lower()) or tok} for t in SESSION_BLOCK]


def block_remove(term):
    with ENGINE_LOCK:
        low = str(term).lower()
        SESSION_BLOCK[:] = [x for x in SESSION_BLOCK if x.lower() != low]
        SESSION_LABEL.pop(low, None)
        return len(SESSION_BLOCK)


def block_reset():
    with ENGINE_LOCK:
        SESSION_BLOCK.clear()
        SESSION_LABEL.clear()


def counts():
    return {"blacklist": engine.blacklist_count() if engine else 0,
            "session_blocks": len(SESSION_BLOCK),
            "session_allows": len(engine.SESSION_ALLOW) if engine else 0,
            "blocked_token": str(getattr(engine, "BLOCKED", "<BLOCKED>"))}


def warmup():
    """Run the startup checks in the BACKGROUND so the window can appear immediately. API calls wait for the self-test
    (api.handle -> wait_ready), so this still fails closed: nothing is washed until the canary passed."""
    global _WARMING
    _WARMING = True
    READY.clear()

    def run():
        global READY_ERR
        try:
            self_test()
            _trace("self-test ok")
        except Exception as e:
            READY_ERR = str(e) if isinstance(e, UserError) else "Startup self-test failed (%s)." % type(e).__name__
            _trace("self-test FAILED")
        READY.set()
        try:
            have_tesseract()
            _trace("ocr canary done (%s)" % _TESS)
        except Exception:
            pass
        try:
            faces_available()
            _trace("face model ready (%s)" % _FACES)
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()


def wait_ready(timeout=60):
    if not _WARMING:
        return
    if not READY.wait(timeout):
        raise UserError("Still starting up; try again in a moment.")
    if READY_ERR:
        raise UserError(READY_ERR)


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
        src_format, icc = im.format, im.info.get("icc_profile")  # the colour profile is not personal; dropping it shifts colours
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
    if icc:
        clean.info["icc_profile"] = icc
    clean.info["src_format"] = src_format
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


def _changed_word_runs(ws, san):
    """Which OCR words of a line did the washer change? -> list of runs (lists of word indexes). Aligns the original words against
    the washed text word by word. Fail-safe: a withheld/dropped line, or a change we cannot attribute to words, boxes the whole line."""
    whole = [list(range(len(ws)))]
    if san.strip() == "<WITHHELD>":
        return whole
    orig, new = [w["text"] for w in ws], san.split()
    idx = []
    for tag, i1, i2, _j1, _j2 in difflib.SequenceMatcher(None, orig, new, autojunk=False).get_opcodes():
        if tag in ("replace", "delete"):
            idx += list(range(i1, i2))
    if not idx:
        return whole
    runs, cur = [], [idx[0]]
    for i in idx[1:]:
        if i == cur[-1] + 1:
            cur.append(i)
        else:
            runs.append(cur)
            cur = [i]
    runs.append(cur)
    return runs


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
                for run in _changed_word_runs(ws, san):  # box only the words that changed, not the whole line
                    boxes.append((min(ws[i]["box"][0] for i in run), min(ws[i]["box"][1] for i in run),
                                  max(ws[i]["box"][2] for i in run), max(ws[i]["box"][3] for i in run)))
        for w, san in zip(words, batch_wash([w["text"] for w in words])):
            if san.strip() != w["text"].strip():
                boxes.append(w["box"])
    return boxes, {"words": total, "low_conf": low}


def png_bytes(img):
    return encode_image(img, "png")


def encode_image(img, fmt):
    """Encode for saving. No metadata is ever written; the colour profile is kept. PNG uses a fast compression level (optimize=True took
    ~10 s on a phone photo); JPEG is 4:4:4 q95 so text edges stay sharp."""
    kw = {"icc_profile": img.info["icc_profile"]} if img.info.get("icc_profile") else {}
    buf = io.BytesIO()
    if fmt == "jpeg":
        img.convert("RGB").save(buf, "JPEG", quality=95, subsampling=0, **kw)
    else:
        img.save(buf, "PNG", compress_level=3, **kw)
    return buf.getvalue()


def preview_encode(img):
    """-> (mime, bytes) for showing in the editor only (the saved file is always rendered from the original pixels)."""
    if img.width * img.height > 1_500_000:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=88)
        return "image/jpeg", buf.getvalue()
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=1)
    return "image/png", buf.getvalue()


# ---- faces: YuNet through OpenCV. Offline, optional, pinned by SHA-256. Faces only (not bodies).
cv2 = None
np = None
_CV_TRIED = _NP_TRIED = False
TRACE_HOOK = None
_WARMING = False
READY = threading.Event()   # set when the startup self-test has finished (see warmup())
READY_ERR = None


def _trace(msg):
    if TRACE_HOOK:
        TRACE_HOOK(msg)


def _numpy():
    """numpy is imported on first use, not at startup (it costs ~0.2 s, more from a cold compressed AppImage)."""
    global np, _NP_TRIED
    if not _NP_TRIED:
        _NP_TRIED = True
        try:
            import numpy as _n
            np = _n
        except Exception:
            np = None
    return np


def _cv():
    global cv2, _CV_TRIED
    if not _CV_TRIED:
        _CV_TRIED = True
        if _numpy() is not None:
            try:
                import cv2 as _c
                try:
                    _c.setLogLevel(0)
                except Exception:
                    pass
                cv2 = _c
            except Exception:
                cv2 = None
    return cv2


MODEL_PATH = os.path.join(HERE, "models", "face_detection_yunet_2023mar.onnx")
MODEL_SUMS = os.path.join(HERE, "models", "SHA256SUMS")
_FACES = None


def _model_ok():
    try:
        want = None
        for ln in open(MODEL_SUMS, encoding="utf-8"):
            h, _, n = ln.strip().partition("  ")
            if n == os.path.basename(MODEL_PATH):
                want = h
        with open(MODEL_PATH, "rb") as fh:
            return bool(want) and hashlib.sha256(fh.read()).hexdigest() == want
    except OSError:
        return False


def _yunet(w, h):
    return _cv().FaceDetectorYN.create(MODEL_PATH, "", (w, h), 0.6, 0.3, 5000)


def faces_available():
    global _FACES
    if _FACES is None:
        _FACES = False
        if _cv() is not None and _numpy() is not None and _model_ok():
            try:
                _yunet(64, 64).detect(np.zeros((64, 64, 3), np.uint8))
                _FACES = True
            except Exception:
                _FACES = False
    return _FACES


def detect_faces(img):
    """-> [(x, y, w, h, score)] in image pixels. Needs faces_available()."""
    _numpy()
    cv = _cv()
    arr = np.ascontiguousarray(np.asarray(img.convert("RGB"))[:, :, ::-1])
    H, W = arr.shape[:2]
    scales = [2400.0 / max(W, H)] if max(W, H) > 2400 else ([1.0, 2.0] if max(W, H) < 1000 else [1.0])
    found = []
    for sc in scales:
        im = arr if sc == 1.0 else cv.resize(arr, None, fx=sc, fy=sc,
                                             interpolation=cv.INTER_CUBIC if sc > 1 else cv.INTER_AREA)
        _, faces = _yunet(im.shape[1], im.shape[0]).detect(im)
        for f in ([] if faces is None else faces):
            found.append((max(0.0, float(f[0]) / sc), max(0.0, float(f[1]) / sc), float(f[2]) / sc, float(f[3]) / sc, float(f[-1])))  # plain floats, not numpy
    keep = []
    for f in sorted(found, key=lambda t: -t[4]):
        if all(_iou(f, k) < 0.4 for k in keep):
            keep.append(f)
    return keep


def _iou(a, b):
    ax1, ay1, bx1, by1 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0, min(ax1, bx1) - max(a[0], b[0])), max(0, min(ay1, by1) - max(a[1], b[1]))
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter + 1e-9)


# ---- shapes: polygons with a fill mode. The server renders the final image (the client only previews).
MODES = ("fill", "blur", "pixelate")
BLUR_MIN_RATIO = 0.05   # blur radius is at least 5% of the shape's long side
PIX_MIN_DIV = 8         # pixelate blocks are at least 1/8 of the shape's short side
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _rect_pts(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _ellipse_pts(cx, cy, rx, ry, n=28):
    return [[cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)] for i in range(n)]


def _merge_boxes(boxes):
    boxes = [list(b) for b in boxes]
    changed = True
    while changed:
        changed = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                inter = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
                small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
                if small > 0 and inter > 0.5 * small:
                    boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    del boxes[j]
                    changed = True
                    break
            if changed:
                break
    return boxes


def parse_shapes(raw, size):
    """Validate client shapes. Fails closed: any malformed shape raises (never silently skipped)."""
    W, H = size
    if not isinstance(raw, list) or len(raw) > 500:
        raise UserError("Too many shapes.")
    out = []
    for s in raw:
        try:
            pts = [(float(x), float(y)) for x, y in s["pts"]]
            mode, color, strength = s["mode"], str(s.get("color", "#000000")), int(s.get("strength", 20))
        except Exception:
            raise UserError("Invalid shape data; nothing was rendered.")
        if not 3 <= len(pts) <= 200 or mode not in MODES or not _COLOR.match(color) or \
                not all(math.isfinite(v) for p in pts for v in p):
            raise UserError("Invalid shape data; nothing was rendered.")
        pts = [(min(max(x, 0.0), W), min(max(y, 0.0), H)) for x, y in pts]
        out.append({"pts": pts, "mode": mode, "color": color, "strength": min(max(strength, 1), 400)})
    return out


def _poly_mask(local, w, h):
    """Polygon mask using the NONZERO winding rule, the same rule the browser canvas uses for the editor preview, so a
    self-intersecting shape is covered identically in the preview and the saved image. (Pillow's own polygon fill is even-odd
    and leaves holes.) Boundary pixels are always included. Scanline over pixel centres."""
    edge = Image.new("L", (w, h), 0)
    ImageDraw.Draw(edge).polygon(local, outline=255)
    if _numpy() is None:  # no numpy: fall back to Pillow's fill (even-odd) plus the boundary
        fill = Image.new("L", (w, h), 0)
        ImageDraw.Draw(fill).polygon(local, fill=255, outline=255)
        return ImageChops.lighter(fill, edge)
    P = np.asarray(local, dtype=float)
    xa, ya = P[:, 0], P[:, 1]
    xb, yb = np.roll(xa, -1), np.roll(ya, -1)
    arr = np.zeros((h, w), np.uint8)
    for row in range(h):
        yc = row + 0.5
        up = (ya <= yc) & (yb > yc)
        dn = (yb <= yc) & (ya > yc)
        sel = up | dn
        if not sel.any():
            continue
        t = (yc - ya[sel]) / (yb[sel] - ya[sel])
        xs = xa[sel] + t * (xb[sel] - xa[sel])
        d = np.where(up[sel], 1, -1)
        o = np.argsort(xs, kind="stable")
        xs, wind = xs[o], np.cumsum(d[o])
        for i in range(len(xs) - 1):
            if wind[i] != 0:
                a = max(0, math.ceil(xs[i] - 0.5))
                b = min(w, math.floor(xs[i + 1] - 0.5) + 1)
                if b > a:
                    arr[row, a:b] = 255
    return ImageChops.lighter(Image.fromarray(arr, "L"), edge)


def render(img, shapes):
    """Flatten shapes onto a copy of img. Hard-edged masks; blur/pixelate strength has enforced minimums."""
    out = img.copy()
    W, H = out.size
    for s in parse_shapes(shapes, out.size):
        xs, ys = [p[0] for p in s["pts"]], [p[1] for p in s["pts"]]
        x0, y0 = max(0, math.floor(min(xs))), max(0, math.floor(min(ys)))
        x1, y1 = min(W, math.ceil(max(xs))), min(H, math.ceil(max(ys)))
        w, h = x1 - x0, y1 - y0
        if w <= 0 or h <= 0:
            continue
        mask = _poly_mask([(x - x0, y - y0) for x, y in s["pts"]], w, h)
        if s["mode"] == "fill":
            region = Image.new("RGB", (w, h), s["color"])
        elif s["mode"] == "blur":
            r = max(s["strength"], BLUR_MIN_RATIO * max(w, h))
            pad = int(3 * r) + 1
            bx0, by0, bx1, by1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
            big = out.crop((bx0, by0, bx1, by1)).filter(ImageFilter.GaussianBlur(r))
            region = big.crop((x0 - bx0, y0 - by0, x0 - bx0 + w, y0 - by0 + h))
        else:
            blk = max(s["strength"], round(min(w, h) / PIX_MIN_DIV), 2)
            small = out.crop((x0, y0, x1, y1)).resize((max(1, -(-w // blk)), max(1, -(-h // blk))), Image.BOX)
            region = small.resize((w, h), Image.NEAREST)
        out.paste(region, (x0, y0), mask)
    return out


def wash_image(data):
    """-> dict(img = clean BASE image (no redaction applied), shapes, warn, info, faces) or None if not an image.
    Shapes are proposals (text via OCR, faces via YuNet); the editor lets the user change them and the server renders."""
    img = load_clean_image(data)
    if img is None:
        return None
    if not have_tesseract():
        raise OcrError("tesseract with English data is required for images (fail-safe: refusing).")
    boxes, st = ocr_boxes(img)
    padded = []
    for x0, y0, x1, y1 in boxes:
        hh = y1 - y0
        px, py = max(2, hh * 0.18), max(2, hh * 0.10)   # tight, so a box does not cover the neighbouring line
        padded.append((max(0, x0 - px), max(0, y0 - py), min(img.width, x1 + px), min(img.height, y1 + py)))
    shapes = [{"kind": "text", "pts": _rect_pts(*b), "mode": "fill", "color": "#000000", "strength": 20}
              for b in _merge_boxes(padded)]
    warn, info = [], []
    have_faces = faces_available()
    if have_faces:
        fs = detect_faces(img)
        for x, y, w, h, sc in fs:
            cx, cy, rx, ry = x + w / 2, y + h * 0.47, w * 0.72, h * 0.78
            shapes.append({"kind": "face", "pts": _ellipse_pts(cx, cy, rx, ry), "ell": [cx, cy, rx, ry],
                           "mode": "pixelate", "color": "#000000", "strength": max(8, round(min(w, h) / 6))})
        info.append("%d face(s) found and pixelated by default (faces only; bodies, tattoos, backgrounds are not detected)." % len(fs))
    else:
        warn.append("Face detection is UNAVAILABLE (OpenCV or the model is missing): people will NOT be detected. Draw shapes over them.")
    if st["words"] == 0:
        warn.append("No text detected, so nothing could be checked automatically.")
    if st["low_conf"]:
        warn.append("%d low-confidence OCR words: some text may be unreadable to the washer." % st["low_conf"])
    warn.append("Handwriting, logos, bodies and non-text identifiers are NOT detected. Check the image and add shapes.")
    return {"img": img, "shapes": shapes, "warn": warn, "info": info, "faces": have_faces,
            "src_format": img.info.get("src_format")}


# --------------------------------------------------------------------------- files (CLI)
def looks_like_text(data):
    if len(data) > MAX_CLI_TEXT_BYTES or b"\x00" in data:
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
    fmt = "jpeg" if res.get("src_format") == "JPEG" else "png"
    return "image", encode_image(render(res["img"], res["shapes"]), fmt), {"withheld": False, "why": "",
                                                                          "redactions": len(res["shapes"]),
                                                                          "warn": res["warn"], "info": res["info"],
                                                                          "ext": "jpg" if fmt == "jpeg" else "png"}
