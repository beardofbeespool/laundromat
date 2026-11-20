"""Transport-neutral Laundromat API, used by the native window (app.py) over its QWebChannel bridge (there is no web server).

handle(route, payload) -> dict, raising core.UserError for safe-to-show errors. No HTTP in here.
"""
import base64
import json
import secrets
import threading

import core
import strip

VERSION = "0.4.6"
IMG = {}
IMG_LOCK = threading.Lock()


def _default(o):
    if hasattr(o, "item"):  # numpy scalars (e.g. from OpenCV) are not JSON serialisable by default
        return o.item()
    raise TypeError("not JSON serialisable: %s" % type(o).__name__)


def dumps(obj):
    return json.dumps(obj, default=_default)


def status(bind, auth=False):
    """Never blocks while the app is warming up: ocr/faces are None ("checking") until the background checks finish."""
    warming = core._WARMING
    if not warming:
        core.have_tesseract()
        core.faces_available()
    return dict(core.counts(), version=VERSION, engine=core.engine is not None, ocr=core._TESS, faces=core._FACES,
                ready=(core.READY.is_set() or not warming), ready_err=core.READY_ERR, bind=bind, auth=bool(auth))


def handle(route, p):
    core.wait_ready()   # fail closed: nothing is washed before the startup self-test has passed
    p = p or {}
    if route == "/api/preview":
        raw = str(p.get("text", ""))
        if len(raw) > core.MAX_TEXT_BYTES:
            raise core.UserError("Too large for the window (64 MB); use the CLI: Laundromat.AppImage wash FILE.")
        manual = bool(p.get("manual"))
        out, info = core.sanitize_info(raw, manual=manual)
        return {"text": out, "manual": manual, "withheld": bool(info.get("withheld")), "flagged": bool(info.get("flagged")), "why": info.get("why", ""),
                "redactions": core.redactions(raw, out), "secret_hits": info.get("secret_hits", 0),
                "blacklist_hits": info.get("blacklist_hits", 0)}
    if route == "/api/blacklist/add":
        return core.bl_add_many(p.get("terms", []))
    if route == "/api/allow":
        return {"allowed": core.allow_add(p.get("term", ""))}
    if route == "/api/allow/reset":
        core.allow_reset()
        return {"allowed": 0}
    if route == "/api/block":
        return {"blocked": core.block_add(p.get("term", ""), p.get("label")), "label": core.norm_label(p.get("label")) or "BLOCKED"}
    if route == "/api/block/list":
        return {"items": core.block_list()}
    if route == "/api/block/remove":
        return {"blocked": core.block_remove(p.get("term", ""))}
    if route == "/api/block/reset":
        core.block_reset()
        return {"blocked": 0}
    if route == "/api/image/prepare":
        res = core.wash_image(base64.b64decode(p.get("data", "")))
        if res is None:
            raise core.UserError("That is not an image.")
        iid = secrets.token_urlsafe(10)
        out_fmt = "jpeg" if res.get("src_format") == "JPEG" else "png"
        with IMG_LOCK:
            while len(IMG) >= 8:
                IMG.pop(next(iter(IMG)))
            IMG[iid] = {"img": res["img"], "fmt": out_fmt}
        mime, blob = core.preview_encode(res["img"])  # display only; the saved file is rendered from the original pixels
        return {"id": iid, "w": res["img"].width, "h": res["img"].height, "shapes": res["shapes"],
                "warn": res["warn"], "info": res["info"], "faces": res["faces"], "out_fmt": out_fmt,
                "min_blur_ratio": core.BLUR_MIN_RATIO, "min_pix_div": core.PIX_MIN_DIV,
                "mime": mime, "b64": base64.b64encode(blob).decode()}
    if route in ("/api/image/render", "/api/image/finish"):
        finish = route.endswith("finish")
        with IMG_LOCK:
            entry = IMG.get(p.get("id"))
        if entry is None:
            raise core.UserError("Image expired (it was released or evicted). Open it again.")
        out = core.render(entry["img"], p.get("shapes", []))  # raises on any malformed shape: fails closed
        if finish:  # NOT consumed: saving twice, or retrying after a failed save, just works. The editor releases it on close.
            fmt = p.get("fmt") or entry["fmt"]
            fmt = fmt if fmt in ("png", "jpeg") else "png"
            return {"b64": base64.b64encode(core.encode_image(out, fmt)).decode(), "ext": "jpg" if fmt == "jpeg" else "png",
                    "mime": "image/jpeg" if fmt == "jpeg" else "image/png"}
        mime, blob = core.preview_encode(out)
        return {"b64": base64.b64encode(blob).decode(), "mime": mime}
    if route == "/api/image/release":
        with IMG_LOCK:
            IMG.pop(p.get("id"), None)
        return {"released": True}
    if route == "/api/strip/options":
        return {"categories": [{"id": c, "label": l} for c, l in strip.CATEGORIES],
                "levels": {k: sorted(v) for k, v in strip.LEVELS.items()}}
    if route == "/api/image/inspect":
        try:
            return strip.inspect(base64.b64decode(p.get("data", "")))
        except ValueError as e:
            raise core.UserError(str(e))
    if route == "/api/image/strip":
        try:
            out, ext, rep = strip.strip(base64.b64decode(p.get("data", "")), level=p.get("level", "everything"),
                                        remove=p.get("remove"), keep_orientation=p.get("keep_orientation", True) is not False,
                                        keep_icc=p.get("keep_icc", True) is not False)
        except ValueError as e:
            raise core.UserError(str(e))
        return {"b64": base64.b64encode(out).decode(), "ext": ext,
                "mime": "image/jpeg" if ext == "jpg" else "image/png" if ext == "png" else "application/octet-stream", "report": rep}
    raise core.UserError("Unknown route.")
