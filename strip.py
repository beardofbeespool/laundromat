"""Metadata stripping with levels and per-category control. No network, pure Python + Pillow.

JPEG and PNG are rewritten at the segment/chunk level: the compressed picture data is copied byte for byte (LOSSLESS, pixels identical).
Other formats (WebP, TIFF, BMP, still GIF) are re-encoded without metadata (WebP lossless) and always lose ALL metadata.

Categories you can remove (checked = removed):  see CATEGORIES.  Always removed: embedded thumbnails, extra embedded images (MPF),
trailing data after the image, unknown junk. Two things can be KEPT because removing them changes how the picture looks:
  * orientation (the rotate flag) - kept as a tiny EXIF block holding only that value
  * the ICC colour profile
"""
import io
import struct
import zlib

from PIL import Image, ImageOps

CATEGORIES = [
    ("gps", "GPS location"),
    ("date", "Date and time (taken, digitized, time zone)"),
    ("camera", "Camera and lens make/model"),
    ("serial", "Serial numbers and unique IDs"),
    ("owner", "Owner, author, copyright, description, user comment"),
    ("software", "Software and editing info"),
    ("maker", "Maker note (vendor-specific data)"),
    ("exposure", "Exposure settings (ISO, aperture, shutter, focal length, flash)"),
    ("xmp", "XMP metadata"),
    ("iptc", "IPTC / Photoshop data"),
    ("comment", "Comments and text chunks"),
    ("other", "Other / unknown tags and segments"),
]
ALL_IDS = [c for c, _ in CATEGORIES]
LABEL = dict(CATEGORIES)
LEVELS = {
    "everything": set(ALL_IDS),
    "privacy": set(ALL_IDS) - {"exposure"},
    "location": {"gps", "xmp"},   # XMP is removed whole because it can repeat the location
}

# EXIF tag -> category. Tags in STRUCT are plain picture structure (kept). Anything unlisted is "other".
_IFD0 = {0x010F: "camera", 0x0110: "camera", 0xC614: "camera", 0xC615: "camera", 0x0131: "software", 0x013C: "software",
         0x0132: "date", 0x013B: "owner", 0x8298: "owner", 0x010E: "owner", 0xC4A5: "maker", 0xC62F: "serial"}
_EXIF = {0x9003: "date", 0x9004: "date", 0x9010: "date", 0x9011: "date", 0x9012: "date", 0x9290: "date", 0x9291: "date", 0x9292: "date",
         0x927C: "maker", 0x9286: "owner", 0xA420: "serial", 0xA430: "owner", 0xA431: "serial", 0xA435: "serial",
         0xA433: "camera", 0xA434: "camera"}
_EXPOSURE = {0x829A, 0x829D, 0x8822, 0x8824, 0x8827, 0x8828, 0x8830, 0x8831, 0x8832, 0x9201, 0x9202, 0x9203, 0x9204, 0x9205, 0x9206,
             0x9207, 0x9208, 0x9209, 0x920A, 0x9214, 0xA20B, 0xA20E, 0xA20F, 0xA210, 0xA214, 0xA215, 0xA217, 0xA401, 0xA402, 0xA403,
             0xA404, 0xA405, 0xA406, 0xA407, 0xA408, 0xA409, 0xA40A, 0xA40B, 0xA40C, 0xA432}
_STRUCT = {0x0100, 0x0101, 0x0102, 0x0103, 0x0106, 0x0115, 0x011A, 0x011B, 0x011C, 0x0128, 0x0213, 0x9000, 0x9101, 0x9102, 0xA000,
           0xA001, 0xA002, 0xA003, 0xA300, 0xA301, 0x0112}
_POINTERS = {0x8769, 0x8825, 0xA005}


def _cat(tag):
    """-> category id, or None for plain structure tags that are always kept."""
    if tag in _STRUCT or tag in _POINTERS:
        return None
    if tag in _IFD0:
        return _IFD0[tag]
    if tag in _EXIF:
        return _EXIF[tag]
    if tag in _EXPOSURE:
        return "exposure"
    return "other"


def remove_set(level="everything", remove=None):
    if level == "custom":
        return {r for r in (remove or []) if r in LABEL}
    if level not in LEVELS:
        raise ValueError("unknown level")
    return set(LEVELS[level])


# ------------------------------------------------------------------ EXIF helpers
def _read_exif(img):
    try:
        return img.getexif()
    except Exception:
        return None


def _exif_counts(ex):
    found = {}
    if ex is None:
        return found

    def add(c, n=1):
        if c:
            found[c] = found.get(c, 0) + n
    try:
        if ex.get_ifd(0x8825):
            add("gps", len(ex.get_ifd(0x8825)))
    except Exception:
        pass
    for tag in ex.keys():
        add(_cat(tag))
    try:
        for tag in ex.get_ifd(0x8769).keys():
            add(_cat(tag))
    except Exception:
        pass
    return found


def _build_exif(ex, remove, keep_orientation):
    """-> payload ('Exif\\0\\0' + TIFF) holding only what is kept, or None if nothing is kept. Fail-safe: any error -> orientation only."""
    ori = ex.get(0x0112) if ex is not None else None
    want_ori = keep_orientation and ori not in (None, 1)
    try:
        out = Image.Exif()
        kept = False
        if want_ori:
            out[0x0112] = ori
            kept = True
        if ex is not None:
            for tag, val in ex.items():
                if tag in _POINTERS or tag == 0x0112:
                    continue
                c = _cat(tag)
                if c is None or c not in remove:
                    out[tag] = val
                    kept = True
            sub = {}
            for tag, val in ex.get_ifd(0x8769).items():
                if tag in _POINTERS:
                    continue
                c = _cat(tag)
                if c is None or c not in remove:
                    sub[tag] = val
            if sub:
                out[0x8769] = sub
                kept = True
            if "gps" not in remove:
                gps = dict(ex.get_ifd(0x8825))
                if gps:
                    out[0x8825] = gps
                    kept = True
        if not kept:
            return None
        blob = out.tobytes()
        return blob if blob.startswith(b"Exif\x00\x00") else b"Exif\x00\x00" + blob
    except Exception:
        return _orientation_only(ori) if want_ori else None


def _orientation_only(ori):
    tiff = b"MM\x00\x2a\x00\x00\x00\x08" + b"\x00\x01" + b"\x01\x12\x00\x03\x00\x00\x00\x01" + struct.pack(">H", ori) + b"\x00\x00" + b"\x00\x00\x00\x00"
    return b"Exif\x00\x00" + tiff


# ------------------------------------------------------------------ JPEG
def _jpeg_walk(data):
    """Yield (kind, marker, payload, start, end); kind in seg|raw|scan|eoi. Entropy-coded data comes as 'scan'."""
    n, i = len(data), 2
    while i < n:
        if data[i] != 0xFF:
            i += 1
            continue
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            return
        m = data[i]
        i += 1
        if m == 0xD9:
            yield ("eoi", m, None, i - 2, i)
            return
        if m == 0x01 or 0xD0 <= m <= 0xD7:
            yield ("raw", m, None, i - 2, i)
            continue
        if i + 2 > n:
            return
        L = int.from_bytes(data[i:i + 2], "big")
        yield ("seg", m, data[i + 2:i + L], i - 2, i + L)
        i += L
        if m == 0xDA:
            j = i
            while True:
                k = data.find(b"\xff", j)
                if k == -1 or k + 1 >= n:
                    j = n
                    break
                nxt = data[k + 1]
                if nxt == 0 or 0xD0 <= nxt <= 0xD7:
                    j = k + 2
                    continue
                j = k
                break
            yield ("scan", None, None, i, j)
            i = j


_XMP = (b"http://ns.adobe.com/xap/1.0/\x00", b"http://ns.adobe.com/xmp/extension/\x00")


def _jpeg_inspect(data):
    info = {"found": {}, "icc": False, "trailing": 0, "extra_segments": []}
    ex_payload = None
    for kind, m, seg, s, e in _jpeg_walk(data):
        if kind == "eoi":
            info["trailing"] = len(data) - e
        if kind != "seg":
            continue
        if m == 0xE1 and seg.startswith(b"Exif\x00\x00"):
            ex_payload = seg
        elif m == 0xE1 and seg.startswith(_XMP):
            info["found"]["xmp"] = info["found"].get("xmp", 0) + 1
        elif m == 0xED:
            info["found"]["iptc"] = info["found"].get("iptc", 0) + 1
        elif m == 0xFE:
            info["found"]["comment"] = info["found"].get("comment", 0) + 1
        elif m == 0xE2 and seg.startswith(b"ICC_PROFILE\x00"):
            info["icc"] = True
        elif m == 0xE2:
            info["extra_segments"].append("multi-picture/FlashPix data")
        elif 0xE1 <= m <= 0xEF and m != 0xEE:
            info["found"]["other"] = info["found"].get("other", 0) + 1
    return info, ex_payload


def _jpeg_strip(data, remove, keep_orientation, keep_icc):
    img = Image.open(io.BytesIO(data))
    ex = _read_exif(img)
    exif_payload = _build_exif(ex, remove, keep_orientation)
    exif_seg = b""
    if exif_payload and len(exif_payload) + 2 <= 65535:
        exif_seg = b"\xff\xe1" + (len(exif_payload) + 2).to_bytes(2, "big") + exif_payload
    elif exif_payload:  # too big for one APP1: drop the vendor note first, then fall back to orientation only
        retry = _build_exif(ex, set(remove) | {"maker"}, keep_orientation)
        if retry and len(retry) + 2 <= 65535:
            exif_seg = b"\xff\xe1" + (len(retry) + 2).to_bytes(2, "big") + retry
        else:
            ori = ex.get(0x0112) if ex is not None else None
            if keep_orientation and ori not in (None, 1):
                o = _orientation_only(ori)
                exif_seg = b"\xff\xe1" + (len(o) + 2).to_bytes(2, "big") + o
    out = bytearray(b"\xff\xd8")
    inserted = not exif_seg
    for kind, m, seg, s, e in _jpeg_walk(data):
        if kind == "eoi":
            break
        if kind in ("raw", "scan"):
            out += data[s:e]
            continue
        keep = True
        if m == 0xE1 and seg.startswith(b"Exif\x00\x00"):
            keep = False
        elif m == 0xE1 and seg.startswith(_XMP):
            keep = "xmp" not in remove
        elif m == 0xED:
            keep = "iptc" not in remove
        elif m == 0xFE:
            keep = "comment" not in remove
        elif m == 0xE0:
            keep = not seg.startswith(b"JFXX")  # JFIF extension = embedded thumbnail
        elif m == 0xE2:
            keep = keep_icc and seg.startswith(b"ICC_PROFILE\x00")
        elif m == 0xEE:
            keep = seg.startswith(b"Adobe")
        elif 0xE1 <= m <= 0xEF:
            keep = "other" not in remove
        if not inserted and m != 0xE0:  # the EXIF block goes right after the JFIF header (or first)
            out += exif_seg
            inserted = True
        if keep:
            out += data[s:e]
    if not inserted:
        out += exif_seg
    out += b"\xff\xd9"
    return bytes(out)


# ------------------------------------------------------------------ PNG
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"sBIT", b"bKGD", b"hIST", b"pHYs", b"acTL",
             b"fcTL", b"fdAT", b"cICP", b"mDCV", b"cLLI"}


def _png_chunks(data):
    i = 8
    while i + 12 <= len(data):
        L = int.from_bytes(data[i:i + 4], "big")
        yield data[i + 4:i + 8], data[i + 8:i + 8 + L], i, i + 12 + L
        i += 12 + L


def _png_inspect(data):
    info = {"found": {}, "icc": False, "trailing": 0, "extra_segments": []}
    end = 8
    for ctype, body, s, e in _png_chunks(data):
        end = e
        if ctype in (b"tEXt", b"zTXt", b"iTXt"):
            key = body.split(b"\x00", 1)[0]
            c = "xmp" if key == b"XML:com.adobe.xmp" else "comment"
            info["found"][c] = info["found"].get(c, 0) + 1
        elif ctype == b"tIME":
            info["found"]["date"] = info["found"].get("date", 0) + 1
        elif ctype == b"iCCP":
            info["icc"] = True
        elif ctype not in _PNG_KEEP and ctype != b"eXIf" and not (ctype[0] & 0x20 == 0):
            info["found"]["other"] = info["found"].get("other", 0) + 1
    info["trailing"] = max(0, len(data) - end)
    return info


def _png_strip(data, remove, keep_orientation, keep_icc):
    ex = _read_exif(Image.open(io.BytesIO(data)))
    payload = _build_exif(ex, remove, False)  # PNG viewers rarely honour orientation; drop it
    out = bytearray(_PNG_SIG)
    wrote_exif = False
    for ctype, body, s, e in _png_chunks(data):
        keep = True
        if ctype in (b"tEXt", b"zTXt", b"iTXt"):
            key = body.split(b"\x00", 1)[0]
            keep = ("xmp" if key == b"XML:com.adobe.xmp" else "comment") not in remove
        elif ctype == b"tIME":
            keep = "date" not in remove
        elif ctype == b"iCCP":
            keep = keep_icc
        elif ctype == b"eXIf":
            keep = False
        elif ctype not in _PNG_KEEP and (ctype[0] & 0x20) != 0:
            keep = "other" not in remove
        if ctype == b"IEND" and payload and not wrote_exif:
            tiff = payload[6:]
            out += struct.pack(">I", len(tiff)) + b"eXIf" + tiff + struct.pack(">I", zlib.crc32(b"eXIf" + tiff) & 0xFFFFFFFF)
            wrote_exif = True
        if keep:
            out += data[s:e]
        if ctype == b"IEND":
            break
    return bytes(out)


# ------------------------------------------------------------------ public API
def detect_format(data):
    if data[:2] == b"\xff\xd8":
        return "jpeg"
    if data[:8] == _PNG_SIG:
        return "png"
    return "other"


def inspect(data):
    """What metadata is in this file? -> dict (no values, just categories and counts)."""
    fmt = detect_format(data)
    exif_found, ori, orient_ok = {}, 1, True
    if fmt == "jpeg":
        info, _ = _jpeg_inspect(data)
    elif fmt == "png":
        info = _png_inspect(data)
    else:
        info = {"found": {}, "icc": False, "trailing": 0, "extra_segments": []}
    try:
        im = Image.open(io.BytesIO(data))
        ex = _read_exif(im)
        exif_found = _exif_counts(ex)
        ori = (ex.get(0x0112) if ex is not None else 1) or 1
        info["icc"] = info["icc"] or bool(im.info.get("icc_profile"))
        info["format"] = im.format
        info["size"] = [im.width, im.height]
    except Exception:
        raise ValueError("Not a readable image.")
    for c, n in exif_found.items():
        info["found"][c] = info["found"].get(c, 0) + n
    info["orientation"] = ori
    info["bytes"] = len(data)
    info["labels"] = {c: LABEL[c] for c in info["found"]}
    return info


def strip(data, level="everything", remove=None, keep_orientation=True, keep_icc=True):
    """-> (bytes, ext, report). report: format, found, removed, kept, lossless, verified, leftover, bytes_in/out, notes."""
    rm = remove_set(level, remove)
    before = inspect(data)
    fmt = detect_format(data)
    notes = []
    ori = before["orientation"]
    bake = (not keep_orientation) and ori not in (None, 1)
    if fmt == "jpeg" and not bake:
        out, ext, lossless = _jpeg_strip(data, rm, keep_orientation, keep_icc), "jpg", True
    elif fmt == "png":
        out, ext, lossless = _png_strip(data, rm, keep_orientation, keep_icc), "png", True
    else:
        out, ext, lossless = _reencode(data, keep_icc, bake, notes), None, False
        ext = ext or _ext_for(out)
        if fmt == "jpeg" and bake:
            notes.append("rotation applied to the pixels and the JPEG re-encoded (q95); nothing else could carry the orientation")
        elif fmt == "other":
            notes.append("this format is re-encoded and ALL metadata is removed (levels do not apply)")
    after = inspect(out)
    removed = [LABEL[c] for c in before["found"] if c in rm]
    if fmt == "other":
        removed = [LABEL[c] for c in before["found"]]
    kept = [LABEL[c] for c in before["found"] if c not in rm and fmt != "other"]
    leftover = [] if fmt == "other" else [c for c in after["found"] if c in rm]
    if fmt == "other":
        leftover = list(after["found"])
    if before["trailing"]:
        removed.append("trailing data after the image (%d bytes)" % before["trailing"])
    if before.get("extra_segments"):
        removed.append("embedded extra images / vendor segments")
    kept_extra = []
    if keep_orientation and ori not in (None, 1) and not bake:
        kept_extra.append("orientation (rotate flag)")
    if keep_icc and before["icc"]:
        kept_extra.append("color profile")
    report = {"format": fmt, "found": {LABEL[c]: n for c, n in before["found"].items()}, "removed": removed, "kept": kept + kept_extra,
              "lossless": lossless, "verified": not leftover and after["trailing"] == 0, "leftover": [LABEL[c] for c in leftover],
              "bytes_in": len(data), "bytes_out": len(out), "notes": notes, "level": level}
    return out, ext, report


def _ext_for(blob):
    f = detect_format(blob)
    if f != "other":
        return "jpg" if f == "jpeg" else "png"
    try:
        return (Image.open(io.BytesIO(blob)).format or "png").lower().replace("jpeg", "jpg")
    except Exception:
        return "png"


def _reencode(data, keep_icc, bake_rotation, notes):
    im = Image.open(io.BytesIO(data))
    fmt = im.format
    if getattr(im, "n_frames", 1) > 1:
        raise ValueError("Animated images are not supported for metadata stripping yet.")
    icc = im.info.get("icc_profile") if keep_icc else None
    if bake_rotation:
        im = ImageOps.exif_transpose(im)
    im.load()
    kw = {"icc_profile": icc} if icc else {}
    buf = io.BytesIO()
    if fmt == "JPEG":
        im.convert("RGB").save(buf, "JPEG", quality=95, subsampling=0, **kw)
    elif fmt == "WEBP":
        im.save(buf, "WEBP", lossless=True, **kw)
    elif fmt in ("TIFF", "BMP", "GIF", "PNG"):
        im.save(buf, fmt, **kw)
    else:
        raise ValueError("Unsupported image format (%s). Convert to JPEG or PNG first." % fmt)
    return buf.getvalue()
