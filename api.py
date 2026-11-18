"""Transport-neutral Laundromat API, shared by the web server (laundromat.py) and the native window (app.py).

handle(route, payload) -> dict, raising core.UserError for safe-to-show errors. No HTTP in here.
"""
import base64
import json
import secrets
import threading

import core

VERSION = "0.2.7"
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
            raise core.UserError("Too large for the live view; use `laundromat wash FILE`.")
        out, info = core.sanitize_info(raw)
        return {"text": out, "withheld": bool(info.get("withheld")), "flagged": bool(info.get("flagged")), "why": info.get("why", ""),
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
        return {"blocked": core.block_add(p.get("term", ""))}
    if route == "/api/block/reset":
        core.block_reset()
        return {"blocked": 0}
    if route == "/api/image/prepare":
        res = core.wash_image(base64.b64decode(p.get("data", "")))
        if res is None:
            raise core.UserError("That is not an image.")
        iid = secrets.token_urlsafe(10)
        with IMG_LOCK:
            while len(IMG) >= 8:
                IMG.pop(next(iter(IMG)))
            IMG[iid] = res["img"]
        return {"id": iid, "w": res["img"].width, "h": res["img"].height, "shapes": res["shapes"],
                "warn": res["warn"], "info": res["info"], "faces": res["faces"],
                "min_blur_ratio": core.BLUR_MIN_RATIO, "min_pix_div": core.PIX_MIN_DIV,
                "b64": base64.b64encode(core.png_bytes(res["img"])).decode()}
    if route in ("/api/image/render", "/api/image/finish"):
        finish = route.endswith("finish")
        with IMG_LOCK:
            img = IMG.get(p.get("id"))
        if img is None:
            raise core.UserError("Image expired. Wash it again.")
        out = core.render(img, p.get("shapes", []))  # raises on any malformed shape: fails closed
        if finish:
            with IMG_LOCK:
                IMG.pop(p.get("id"), None)
        return {"b64": base64.b64encode(core.png_bytes(out)).decode()}
    raise core.UserError("Unknown route.")
