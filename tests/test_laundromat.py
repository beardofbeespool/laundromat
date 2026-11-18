"""Laundromat tests. FAKE DATA ONLY. Run: python3 -I tests/test_laundromat.py"""
import base64, io, json, os, re, subprocess, sys, tempfile, time, urllib.error, urllib.request
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import core
from PIL import Image, ImageDraw, ImageFont
PY = [sys.executable, "-I", os.path.join(HERE, "laundromat.py")]
ok = lambda m: print("ok  ", m)
def bad(m): print("FAIL", m); global FAILED; FAILED = True
FAILED = False

core.self_test(); ok("self-test")
t = "Name: Pete Smith 345-03-2334 pw=hunter2secret tel (555) 123-4567 10.1.2.3"
out = core.wash_text(t)
for leak in ("Pete", "345-03-2334", "hunter2secret", "123-4567", "10.1.2.3"):
    (bad if leak in out else ok)("text wash: " + ("LEAKED " + leak if leak in out else "removed " + leak))
core.block_add("zebulon"); o = core.wash_text("hi Zebulon, zebulonian")
(ok if "Zebulon" not in o and "zebulonian" in o else bad)("session block: whole-word, case-insensitive")
core.allow_add("345-03-2334"); (ok if "345-03-2334" in core.wash_text(t) else bad)("session allow honours supplement rules")
core.allow_reset(); core.block_reset()

d = tempfile.mkdtemp()
open(f"{d}/a.log", "w").write("login jane.doe@example.com ssn 123-45-6789\n")
open(f"{d}/b.bin", "wb").write(bytes(range(256)))
r = subprocess.run(PY + ["wash", f"{d}/a.log", f"{d}/b.bin"], capture_output=True, text=True)
(ok if os.path.exists(f"{d}/a.clean.log") else bad)("cli wash writes NAME.clean.EXT")
c = open(f"{d}/a.clean.log").read()
(ok if "jane.doe" not in c and "123-45-6789" not in c else bad)("cli wash output is clean")
(ok if "SKIPPED" in r.stderr and r.returncode != 0 else bad)("cli skips binary, non-zero exit")
r2 = subprocess.run(PY + ["wash", f"{d}/a.log"], capture_output=True, text=True)
(ok if "EXISTS" in r2.stderr else bad)("cli never overwrites without --force")
r3 = subprocess.run(PY + ["wash"], input="mail jane.doe@example.com", capture_output=True, text=True)
(ok if r3.returncode == 0 and "jane.doe" not in r3.stdout else bad)("stdin filter")

def mk(dark):
    im = Image.new("RGB", (900, 260), (20, 20, 20) if dark else (255, 255, 255))
    f = ImageFont.truetype("/usr/share/fonts/TTF/DejaVuSans.ttf", 34)
    dr = ImageDraw.Draw(im); fg = (240, 240, 240) if dark else (0, 0, 0)
    dr.text((20, 20), "Hello this is a harmless line", fill=fg, font=f)
    dr.text((20, 90), "contact jane.doe@example.com", fill=fg, font=f)
    dr.text((20, 160), "server at 192.168.77.5 today", fill=fg, font=f)
    return im
for dark in (False, True):
    b = io.BytesIO(); mk(dark).save(b, "PNG")
    kind, png, info = core.wash_bytes(b.getvalue())
    img = Image.open(io.BytesIO(png)).convert("RGB")
    txt = " ".join(w["text"] for w in core._parse_tsv(core._tesseract_tsv(img, 3), 1) + core._parse_tsv(core._tesseract_tsv(Image.eval(img, lambda v: 255 - v), 3), 1))
    good = "harmless" in txt and "jane" not in txt and "192" not in txt
    (ok if good else bad)("image wash dark=%s: PII boxed out, harmless line kept, full-res %s" % (dark, img.size == (900, 260)))

# regression: user's real screenshot (fake demo data) and tesseract WITHOUT its configs dir (the AppImage bug)
shot = open(os.path.join(HERE, "tests/fixtures/demo_screenshot.png"), "rb").read()
res = core.wash_image(shot)
(ok if res and res["auto_boxes"] > 0 and not any("No text detected" in w for w in res["warn"]) else bad)("real screenshot: text found and boxed (%s boxes)" % (res and res["auto_boxes"]))
import shutil, glob
td = tempfile.mkdtemp()
src = next(iter(glob.glob("/usr/share/tessdata/eng.traineddata") + glob.glob("/usr/share/tesseract-ocr/*/tessdata/eng.traineddata")))
shutil.copy(src, td)
old = os.environ.get("TESSDATA_PREFIX"); os.environ["TESSDATA_PREFIX"] = td
try:
    img = core.load_clean_image(shot)
    n = len(core._parse_tsv(core._tesseract_tsv(img, 3), 1))
    (ok if n > 50 else bad)("OCR works with NO tessdata/configs dir (%d words)" % n)
finally:
    (os.environ.__setitem__("TESSDATA_PREFIX", old) if old else os.environ.pop("TESSDATA_PREFIX", None))
(ok if core._ocr_canary() else bad)("OCR canary passes")

# server + self-hosting rules
def srv(host, port, env=None):
    e = dict(os.environ, **(env or {}))
    return subprocess.Popen(PY + ["serve", "--host", host, "--port", str(port)], env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
p = srv("0.0.0.0", 8791); p.wait(timeout=20)
(ok if p.returncode != 0 and "LAUNDROMAT_PASSWORD" in p.stderr.read() else bad)("refuses LAN bind without a password")
p = srv("127.0.0.2", 8792, {"LAUNDROMAT_PASSWORD": "testpw"}); time.sleep(4)
def get(url, auth=None, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    if auth: req.add_header("Authorization", "Basic " + base64.b64encode(("u:" + auth).encode()).decode())
    try: return urllib.request.urlopen(req, timeout=10).status
    except urllib.error.HTTPError as e: return e.code
try:
    (ok if get("http://127.0.0.2:8792/") == 401 else bad)("LAN mode: 401 without password")
    (ok if get("http://127.0.0.2:8792/", "wrong") == 401 else bad)("LAN mode: 401 with wrong password")
    (ok if get("http://127.0.0.2:8792/", "testpw") == 200 else bad)("LAN mode: 200 with password")
    (ok if get("http://127.0.0.2:8792/api/preview", "testpw", b"{}") == 403 else bad)("POST without token rejected")
finally:
    p.terminate()
p = srv("127.0.0.1", 8793); time.sleep(4)
try:
    (ok if get("http://127.0.0.1:8793/") == 200 else bad)("loopback: page served")
    (ok if get("http://127.0.0.1:8793/", headers={"Host": "evil.com"}) == 403 else bad)("loopback: bad Host header rejected")
finally:
    p.terminate()
print("\nRESULT:", "FAILURES" if FAILED else "all passed")
sys.exit(1 if FAILED else 0)
