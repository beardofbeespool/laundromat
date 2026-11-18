"""Metadata stripping tests. FAKE DATA ONLY. Run: python3 -I -W ignore tests/test_strip.py"""
import io, os, struct, sys, time, zlib
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import strip
from PIL import Image, ImageCms, ImageChops
from PIL.TiffImagePlugin import IFDRational as R
FAILED = False
def ok(m): print("ok  ", m)
def bad(m):
    global FAILED; FAILED = True; print("FAIL", m)
def check(c, m): (ok if c else bad)(m)

def make_jpeg(orientation=6, progressive=False, size=(240, 160)):
    im = Image.new("RGB", size)
    px = im.load()
    for y in range(size[1]):
        for x in range(size[0]):
            px[x, y] = ((x * 7) % 256, (y * 5) % 256, ((x + y) * 3) % 256)
    ex = Image.Exif()
    ex[0x010F] = "FakeCam"; ex[0x0110] = "Model 9000"; ex[0x0131] = "FakeSoft 1.2"; ex[0x0132] = "2015:10:17 08:01:12"
    ex[0x013B] = "Jane Example"; ex[0x8298] = "(c) Jane Example"; ex[0x0112] = orientation
    ex[0x8769] = {0x829A: R(1, 250), 0x8827: 400, 0x9003: "2015:10:17 08:01:12", 0xA431: "SN123456", 0xA434: "FakeLens 50mm",
                  0x9286: b"ASCII\x00\x00\x00private note", 0xA420: "UID-0001", 0x920A: R(50, 1)}
    ex[0x8825] = {1: "N", 2: (R(41, 1), R(52, 1), R(30, 1)), 3: "W", 4: (R(87, 1), R(37, 1), R(40, 1))}
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90, exif=ex.tobytes(), icc_profile=icc, progressive=progressive)
    d = buf.getvalue()
    def app(m, payload): return bytes([0xFF, m]) + (len(payload) + 2).to_bytes(2, "big") + payload
    extra = app(0xE1, b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta>fake</x:xmpmeta>") + app(0xED, b"Photoshop 3.0\x008BIM fake iptc") + app(0xFE, b"a fake comment") + app(0xE4, b"vendor junk")
    d = d[:2] + extra + d[2:] + b"TRAILER-SECRET-DATA" * 20
    return d, im, icc

def pixels_equal(a, b):
    ia, ib = Image.open(io.BytesIO(a)).convert("RGB"), Image.open(io.BytesIO(b)).convert("RGB")
    return ia.size == ib.size and ImageChops.difference(ia, ib).getbbox() is None

src, orig_im, icc = make_jpeg()
info = strip.inspect(src)
for c in ("gps", "date", "camera", "serial", "owner", "software", "exposure", "xmp", "iptc", "comment", "other"):
    check(c in info["found"], "inspect finds %s in a loaded test JPEG" % c)
check(info["trailing"] > 0 and info["icc"] and info["orientation"] == 6, "inspect reports trailing data, the ICC profile and orientation")

out, ext, rep = strip.strip(src)   # default = everything
a = strip.inspect(out)
check(ext == "jpg" and rep["lossless"] and rep["verified"], "default level 'everything': lossless, verified clean")
check(not a["found"] and a["trailing"] == 0, "everything: no categories left, trailing data gone (%s)" % a["found"])
check(pixels_equal(src, out), "everything: decoded pixels are IDENTICAL (lossless)")
check(Image.open(io.BytesIO(out)).getexif().get(0x0112) == 6, "everything: orientation kept (display stays correct)")
check(Image.open(io.BytesIO(out)).info.get("icc_profile") == icc, "everything: color profile kept")
check(b"FakeCam" not in out and b"Jane Example" not in out and b"SN123456" not in out and b"TRAILER-SECRET" not in out and b"fake iptc" not in out
      and b"fake</x:xmpmeta>" not in out and b"a fake comment" not in out and b"private note" not in out, "everything: no fake private string survives in the file bytes")

out, _, rep = strip.strip(src, level="privacy")
a = strip.inspect(out)
check(list(a["found"]) == ["exposure"] and pixels_equal(src, out), "privacy: only exposure settings remain, pixels identical (%s)" % a["found"])
ex = Image.open(io.BytesIO(out)).getexif()
check(ex.get_ifd(0x8769).get(0x8827) == 400, "privacy: ISO value preserved exactly")

out, _, rep = strip.strip(src, level="location")
a = strip.inspect(out)
check("gps" not in a["found"] and "xmp" not in a["found"] and {"camera", "date", "owner", "iptc", "comment"} <= set(a["found"]),
      "location: GPS and XMP removed, everything else kept (%s)" % sorted(a["found"]))

out, _, rep = strip.strip(src, level="custom", remove=["serial"])
a = strip.inspect(out)
check("serial" not in a["found"] and {"gps", "camera", "date", "owner", "exposure", "xmp"} <= set(a["found"]), "custom: only serial numbers removed")
check(b"SN123456" not in out and b"UID-0001" not in out, "custom: serial values are really gone from the bytes")

out, _, rep = strip.strip(src, level="custom", remove=[])
check(not rep["removed"] or all("trailing" in r or "embedded" in r for r in rep["removed"]), "custom with nothing ticked removes only always-removed junk")

out, _, rep = strip.strip(src, keep_icc=False)
check(not Image.open(io.BytesIO(out)).info.get("icc_profile") and pixels_equal(src, out), "keep_icc=False drops the color profile")

out, ext, rep = strip.strip(src, keep_orientation=False)
w0, h0 = orig_im.size
im2 = Image.open(io.BytesIO(out))
check(im2.size == (h0, w0) and not rep["lossless"] and strip.inspect(out)["orientation"] == 1, "dropping orientation bakes the rotation into the pixels (re-encoded, noted)")

prog, _, _ = make_jpeg(progressive=True)
out, _, rep = strip.strip(prog)
check(pixels_equal(prog, out) and not strip.inspect(out)["found"], "progressive JPEG (multiple scans) strips losslessly too")

big = Image.new("RGB", (4000, 3000)); bg = io.BytesIO(); big.save(bg, "JPEG", quality=85, exif=Image.Exif().tobytes() if False else b"")
bigd = bg.getvalue(); t0 = time.time(); strip.strip(bigd); dt = time.time() - t0
check(dt < 3.0, "a 12-megapixel JPEG strips in %.2fs (no re-encoding)" % dt)

# ------------------------------------------------------------------ PNG
def make_png():
    im = Image.new("RGB", (120, 80)); px = im.load()
    for y in range(80):
        for x in range(120): px[x, y] = ((x * 9) % 256, (y * 11) % 256, 77)
    from PIL.PngImagePlugin import PngInfo
    pi = PngInfo(); pi.add_text("parameters", "prompt: a fake secret prompt"); pi.add_text("Author", "Jane Example")
    pi.add_itxt("XML:com.adobe.xmp", "<x:xmpmeta>fake xmp</x:xmpmeta>")
    ex = Image.Exif(); ex[0x010F] = "FakeCam"; ex[0x8825] = {1: "N", 2: (R(41, 1), R(52, 1), R(30, 1))}
    buf = io.BytesIO(); im.save(buf, "PNG", pnginfo=pi, exif=ex.tobytes(), icc_profile=icc)
    d = buf.getvalue()
    tchunk = struct.pack(">I", 7) + b"tIME" + b"\x07\xdf\x0a\x11\x08\x01\x0c"
    tchunk += struct.pack(">I", zlib.crc32(b"tIME" + b"\x07\xdf\x0a\x11\x08\x01\x0c") & 0xFFFFFFFF)
    iend = d.rfind(b"IEND") - 4
    return d[:iend] + tchunk + d[iend:], im

png, pim = make_png()
pi_ = strip.inspect(png)
check({"comment", "xmp", "date", "gps", "camera"} <= set(pi_["found"]), "inspect finds text, XMP, timestamp, GPS and camera in a PNG (%s)" % sorted(pi_["found"]))
out, ext, rep = strip.strip(png)
types = [c[0] for c in strip._png_chunks(out)]
check(ext == "png" and not any(t in types for t in (b"tEXt", b"iTXt", b"zTXt", b"tIME", b"eXIf")) and pixels_equal(png, out), "PNG everything: text/XMP/time/EXIF chunks gone, pixels identical")
check(b"fake secret prompt" not in out and b"FakeCam" not in out and b"Jane Example" not in out, "PNG: no fake private string survives")
check(Image.open(io.BytesIO(out)).info.get("icc_profile") == icc, "PNG: color profile kept")
out, _, rep = strip.strip(png, level="custom", remove=["comment"])
types = [c[0] for c in strip._png_chunks(out)]
check(b"tEXt" not in types and b"iTXt" in types and b"tIME" in types, "PNG custom: only text comments removed; XMP and timestamp kept")

# ------------------------------------------------------------------ other formats + errors
wb = io.BytesIO(); pim.save(wb, "WEBP", lossless=True, exif=Image.Exif().tobytes())
out, ext, rep = strip.strip(wb.getvalue())
check(ext == "webp" and not rep["lossless"] and any("re-encoded" in n for n in rep["notes"]), "WebP is re-encoded without metadata and the report says so")
try: strip.inspect(b"not an image at all"); bad("garbage accepted")
except ValueError: ok("garbage input is rejected cleanly")
try: strip.remove_set("bogus"); bad("unknown level accepted")
except ValueError: ok("unknown level is rejected")
check(set(strip.remove_set("custom", ["gps", "nonsense"])) == {"gps"}, "custom ignores unknown category ids")

print("\nRESULT:", "FAILURES" if FAILED else "all passed")
sys.exit(1 if FAILED else 0)
