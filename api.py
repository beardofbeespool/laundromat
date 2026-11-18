"""Transport-neutral Laundromat API, shared by the web server (laundromat.py) and the native window (app.py).

handle(route, payload) -> dict, raising core.UserError for safe-to-show errors. No HTTP in here.
"""
import base64
import secrets
import threading

import core

VERSION = "0.1.0"
IMG = {}
IMG_LOCK = threading.Lock()


def status(bind, auth=False):
    return dict(core.counts(), version=VERSION, engine=core.engine is not None,
                ocr=core.have_tesseract(), bind=bind, auth=bool(auth))


def handle(route, p):
    p = p or {}
    if route == "/api/preview":
        raw = str(p.get("text", ""))
        if len(raw) > core.MAX_TEXT_BYTES:
            raise core.UserError("Too large for the live view; use `laundromat wash FILE`.")
        out, info = core.sanitize_info(raw)
        return {"text": out, "withheld": bool(info.get("withheld")), "why": info.get("why", ""),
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
        return {"id": iid, "w": res["img"].width, "h": res["img"].height, "auto_boxes": res["auto_boxes"],
                "warn": res["warn"], "b64": base64.b64encode(core.png_bytes(res["img"])).decode()}
    if route == "/api/image/finish":
        with IMG_LOCK:
            img = IMG.pop(p.get("id"), None)
        if img is None:
            raise core.UserError("Image expired. Wash it again.")
        if p.get("ack") is not True:
            raise core.UserError("Review and approve the image first.")
        boxes = []
        for b in p.get("boxes", []):
            try:
                x, y, w, h = (float(v) for v in b)
                boxes.append((x, y, x + w, y + h))
            except Exception:
                pass
        core.paint(img, boxes, pad_ratio=0)
        return {"b64": base64.b64encode(core.png_bytes(img)).decode()}
    raise core.UserError("Unknown route.")
