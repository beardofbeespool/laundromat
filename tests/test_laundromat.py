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
(ok if res and len(res["shapes"]) > 0 and not any("No text detected" in w for w in res["warn"]) else bad)("real screenshot: text found and proposed as shapes (%s)" % (res and len(res["shapes"])))
(ok if res and all(s["kind"] in ("text", "face") for s in res["shapes"]) else bad)("shapes are editable proposals, base image is unredacted")
base_px = list(core.load_clean_image(shot).getdata())[:2000]
(ok if list(res["img"].getdata())[:2000] == base_px else bad)("wash_image returns the clean BASE (redaction happens only in render)")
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

# save flow (bugs from a real session): saving must not consume the image, large photos must encode fast, JPEG/PNG choice, strip routes
import api as _api5, base64 as _b645, io as _io5, time as _t5
from PIL import Image as _I5
big = _I5.new("RGB", (4000, 3000)); _px = big.load()
for _y in range(0, 3000, 3):
    for _x in range(0, 4000, 4): _px[_x, _y] = ((_x * 3) % 256, (_y * 5) % 256, 90)
_bb = _io5.BytesIO(); big.save(_bb, "JPEG", quality=85); photo = _bb.getvalue()
t0 = _t5.time(); pr = _api5.handle("/api/image/prepare", {"data": _b645.b64encode(photo).decode()}); t_prep = _t5.time() - t0
(ok if pr["mime"] == "image/jpeg" and pr["out_fmt"] == "jpeg" else bad)("12 MP photo: editor preview is JPEG and the default save format follows the source (jpeg)")
t0 = _t5.time(); f1 = _api5.handle("/api/image/finish", {"id": pr["id"], "shapes": []}); t_fin = _t5.time() - t0
(ok if t_fin < 6.0 else bad)("saving a 12 MP photo takes %.1fs (was ~10 s with PNG optimize); prepare took %.1fs" % (t_fin, t_prep))
f2 = _api5.handle("/api/image/finish", {"id": pr["id"], "shapes": []})
(ok if f2["b64"] and f2["ext"] == "jpg" and _b645.b64decode(f2["b64"])[:2] == b"\xff\xd8" else bad)("saving twice works (the image is no longer consumed) and returns a real JPEG")
f3 = _api5.handle("/api/image/finish", {"id": pr["id"], "shapes": [], "fmt": "png"})
(ok if f3["ext"] == "png" and _b645.b64decode(f3["b64"])[:4] == b"\x89PNG" else bad)("format can be switched to PNG at save time")
_api5.handle("/api/image/release", {"id": pr["id"]})
try: _api5.handle("/api/image/finish", {"id": pr["id"], "shapes": []}); bad("finish worked after release")
except core.UserError: ok("after release the id is gone with a clear message")
opts = _api5.handle("/api/strip/options", {})
(ok if len(opts["categories"]) == 12 and set(opts["levels"]) == {"everything", "privacy", "location"} else bad)("strip options route lists the 12 categories and the 3 presets")
import strip as _st5
_src = open("tests/test_strip.py").read().split("src, orig_im, icc = make_jpeg()")[0]
_ns = {"__name__": "helpers", "__file__": os.path.abspath("tests/test_strip.py")}; exec(compile(_src, "helpers", "exec"), _ns)
_jpg, _, _ = _ns["make_jpeg"]()
_ins = _api5.handle("/api/image/inspect", {"data": _b645.b64encode(_jpg).decode()})
(ok if "gps" in _ins["found"] and _ins["trailing"] > 0 else bad)("inspect route reports what a photo contains")
_s = _api5.handle("/api/image/strip", {"data": _b645.b64encode(_jpg).decode()})
(ok if _s["ext"] == "jpg" and _s["report"]["verified"] and _s["report"]["lossless"] and not _st5.inspect(_b645.b64decode(_s["b64"]))["found"] else bad)("strip route: default level removes everything, lossless, verified")
_s2 = _api5.handle("/api/image/strip", {"data": _b645.b64encode(_jpg).decode(), "level": "custom", "remove": ["gps"]})
_f2 = _st5.inspect(_b645.b64decode(_s2["b64"]))["found"]
(ok if "gps" not in _f2 and "camera" in _f2 else bad)("strip route: custom selection removes only what was ticked")
try: _api5.handle("/api/image/strip", {"data": _b645.b64encode(b"nope").decode()}); bad("strip accepted garbage")
except core.UserError: ok("strip route rejects non-images with a clean error")

# polygon fill rule: nonzero winding (same as the editor's canvas), proven against a brute-force winding number
import math as _m, random
from PIL import Image as _I
def _winding(p, poly):
    wn = 0
    for i in range(len(poly)):
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % len(poly)]
        if y0 <= p[1] < y1 or y1 <= p[1] < y0:
            xi = x0 + (p[1] - y0) * (x1 - x0) / (y1 - y0)
            if xi > p[0]: wn += 1 if y1 > y0 else -1
    return wn
star = [[100 + 80 * _m.cos(_m.radians(-90 + 144 * i)), 100 + 80 * _m.sin(_m.radians(-90 + 144 * i))] for i in range(5)]
white = _I.new("RGB", (200, 200), (255, 255, 255))
so = core.render(white, [{"pts": star, "mode": "fill", "color": "#000000", "strength": 5}])
(ok if so.getpixel((100, 100)) == (0, 0, 0) else bad)("self-intersecting star is filled solid, including its center (matches the editor preview)")
random.seed(11); mism = 0; checked = 0
for trial in range(12):
    poly = [[random.uniform(5, 195), random.uniform(5, 195)] for _ in range(random.choice([3, 5, 7, 9, 12]))]
    mk = core._poly_mask([tuple(p) for p in poly], 200, 200).load()
    for _ in range(400):
        p = (random.randrange(200) + 0.5, random.randrange(200) + 0.5)
        if _winding(p, [tuple(q) for q in poly]) != 0:   # winding says inside -> mask must cover it
            checked += 1; mism += (mk[int(p[0]), int(p[1])] != 255)
(ok if mism == 0 and checked > 200 else bad)("nonzero mask covers every point a brute-force winding test says is inside (%d points, %d misses)" % (checked, mism))
rc = core.render(white, [{"pts": [[10, 10], [60, 10], [60, 40], [10, 40]], "mode": "fill", "color": "#000000", "strength": 5}])
(ok if rc.getpixel((10, 10)) == (0, 0, 0) and rc.getpixel((59, 39)) == (0, 0, 0) and rc.getpixel((61, 41)) == (255, 255, 255) else bad)("rectangles still cover their corners and nothing beyond")

# API: download needs no approval flag any more, but malformed shapes still fail closed
import api as _api2, base64 as _b64
prep = _api2.handle("/api/image/prepare", {"data": _b64.b64encode(shot).decode()})
okfin = _api2.handle("/api/image/finish", {"id": prep["id"], "shapes": [s for s in prep["shapes"]][:2]})
(ok if okfin.get("b64") else bad)("finish works without an ack flag")
prep2 = _api2.handle("/api/image/prepare", {"data": _b64.b64encode(shot).decode()})
try: _api2.handle("/api/image/finish", {"id": prep2["id"], "shapes": [{"pts": [[0, 0]], "mode": "fill"}]}); bad("malformed shape accepted by finish")
except core.UserError: ok("finish still rejects malformed shapes")
(ok if all("ell" in s for s in prep["shapes"] if s["kind"] == "face") else bad)("face shapes carry their true ellipse (ell)")

# regression: numpy numbers (OpenCV face boxes) once broke JSON encoding and hung the native window
import numpy as _np, json as _json
import api as _api
(ok if _json.loads(_api.dumps({"x": _np.float32(1.5), "y": [_np.int64(3)]})) == {"x": 1.5, "y": [3]} else bad)("api.dumps handles numpy numbers")
if core.faces_available():
    f = core.detect_faces(core.load_clean_image(shot))
    (ok if all(type(v) is float for t_ in f for v in t_) else bad)("detect_faces returns plain floats")

# host names: the reverse-DNS name next to an IP is redacted; plain public domains and file names are not
hn = core.wash_text("64 bytes from ncorda-ao-in-f14.1e100.net (192.168.77.5): icmp_seq=1 ttl=120")
(ok if "1e100" not in hn and "ncorda" not in hn and "icmp_seq=1" in hn and "ttl=120" in hn else bad)("3-label host name redacted, rest of the line kept")
keep = core.wash_text("ping google.com and open report.final.csv then v1.2.3 and config.yaml")
(ok if all(x in keep for x in ("google.com", "report.final.csv", "v1.2.3", "config.yaml")) else bad)("public 2-label domain, file names and versions are left alone")
pv = core.wash_text("nas.local printer.lan https://www.example.com/path mail jane.doe@example.com")
(ok if "nas.local" not in pv and "printer.lan" not in pv and "www.example.com" not in pv else bad)("private-TLD names and URL hosts redacted")
core.allow_add("www.example.com"); (ok if "www.example.com" in core.wash_text("see https://www.example.com/x") else bad)("session allow still overrides the host rule"); core.allow_reset()

# OCR boxes only the words that need redacting (not whole lines)
from PIL import ImageFont as _F, ImageDraw as _D
_fnt = _F.load_default(size=30)
_lines = ["64 bytes from host-a1.example.net (192.168.77.5): icmp_seq=1 ttl=120 time=8.72 ms", "all good here nothing to hide on this line"]
_im = _I.new("RGB", (1500, 140), "white"); _d = _D.Draw(_im)
for _i, _l in enumerate(_lines): _d.text((20, 15 + _i * 55), _l, fill="black", font=_fnt)
_bx, _st = core.ocr_boxes(_im)
_ip_boxes = [b for b in _bx if b[1] < 60]            # boxes on the first line
_widest = max((b[2] - b[0] for b in _ip_boxes), default=0)
_line_w = 1460
(ok if _ip_boxes and _widest < 0.55 * _line_w else bad)("OCR boxes the IP/host words only, not the whole line (widest box %d of ~%d px)" % (_widest, _line_w))
(ok if not [b for b in _bx if b[1] > 60] else bad)("a line with nothing to hide gets no box")
(ok if core._changed_word_runs([{"text": "a"}, {"text": "b"}], "<WITHHELD>") == [[0, 1]] else bad)("withheld line falls back to boxing the whole line")
(ok if core._changed_word_runs([{"text": "x"}, {"text": "(1.2.3.4):"}, {"text": "y"}], "x (<IPV4>): y") == [[1]] else bad)("token diff isolates the changed word")

# strict vs best effort: a suspected leftover withholds everything in strict mode, but is shown with a warning otherwise
_orig_resid = core.engine.residual_findings
core.engine.residual_findings = lambda text, terms=None: ["email"]
try:
    s_out, s_info = core.sanitize_info("server 192.168.77.5 up", strict=True)
    b_out, b_info = core.sanitize_info("server 192.168.77.5 up", strict=False)
    (ok if s_info["withheld"] and s_out.startswith("[output withheld") and "192" not in s_out else bad)("strict mode: suspected leftover -> withheld marker only (my own filter relies on this)")
    (ok if b_info["flagged"] and not b_info["withheld"] and "<IPV4>" in b_out and "192.168" not in b_out and "email" in b_info["why"] else bad)("best effort: redacted text is returned with a FLAGGED warning (%s)" % b_info["why"])
    import api as _api4
    pv = _api4.handle("/api/preview", {"text": "server 192.168.77.5 up"})
    (ok if pv["flagged"] and not pv["withheld"] and "<IPV4>" in pv["text"] else bad)("preview API reports flagged and still returns the redacted text")
    try: core.wash_text("x 192.168.77.5"); bad("wash_text (strict) accepted a flagged result")
    except core.UserError: ok("wash_text stays strict (self-test uses it)")
finally:
    core.engine.residual_findings = _orig_resid
import subprocess as _sp
r_ = _sp.run([sys.executable, "-I", os.path.join(HERE, "laundromat.py"), "wash", "--strict"], input="mail jane.doe@example.com", capture_output=True, text=True)
(ok if r_.returncode == 0 and "jane.doe" not in r_.stdout else bad)("tools/wash path (--strict) still filters stdin")

# startup: warm-up runs in the background; status never blocks while checking; washing waits for the self-test and fails closed
import time as _t
import api as _api3
core._TESS = None; core._FACES = None
core.READY.clear(); core._WARMING = True
t0 = _t.time(); st = _api3.status("native"); dt = _t.time() - t0
(ok if dt < 0.3 and st["ocr"] is None and st["faces"] is None and st["ready"] is False else bad)("status returns at once while warming up (%.3fs, ocr/faces pending)" % dt)
core.warmup()
core.READY.wait(20)
for _ in range(100):
    if core._TESS is not None and core._FACES is not None: break
    _t.sleep(0.1)
st = _api3.status("native")
(ok if st["ready"] and st["ocr"] is True and st["ready_err"] is None else bad)("background warm-up finishes: self-test ok, OCR canary ok (faces=%s)" % st["faces"])
(ok if _api3.handle("/api/preview", {"text": "mail jane.doe@example.com"})["text"].count("<EMAIL>") == 1 else bad)("washing works after warm-up")
core.READY_ERR = "forced failure"; core._WARMING = True
try: _api3.handle("/api/preview", {"text": "x"}); bad("washing ran although the self-test failed")
except core.UserError: ok("washing is refused when the startup self-test failed (fails closed)")
core.READY_ERR = None; core._WARMING = False

# regression: the "Name:" rule must stay on its own line (it once swallowed words from the next line)
nm = core.wash_text("Name: Jordan Rivera\nthe next line stays intact\nDr Smith\nand this too")
(ok if "the next line stays intact" in nm and "and this too" in nm and "Jordan" not in nm and "Smith" not in nm else bad)("name rule redacts the name but not following lines")

# batching must never change what gets flagged: compare with one-call-per-item on varied fake lines
lines = ["hello world", "mail jane.doe@example.com now", "server 192.168.77.5 up", "api_key=sk-demo-0123456789abcdef0123456789",
         "token: abc123def456", "wrote /home/jordan/reports/q3.csv", "mac 00:1a:2b:3c:4d:5e", "uuid 123e4567-e89b-12d3-a456-426614174000",
         "password=hunter2secret", "Name: Jordan Rivera", "ssn 123-45-6789", "(555) 010-9999", "card 4111 1111 1111 1111", "nothing here",
         "serial number: ABC1234567", "SN ABCD-1234-EFGH", "eth0", "enp5s0", "UTC", "Author", "Publisher", "[IP Ranges] info", "x",
         "key", "api_key", "=", "token:", "password", "192.168.1.1", "alice", "/etc/hostname", "2026-11-17T09:12:44Z"]
single = core._wash_each(lines); batched = core.batch_wash(lines)
diff = [(a_, b_) for a_, b_ in zip(single, batched) if a_ != b_]
(ok if not diff else bad)("batched washing == one-by-one on %d varied lines (%d differences)" % (len(lines), len(diff)))
(ok if core.batch_wash(["a b", "a b", "c"]) == core._wash_each(["a b", "a b", "c"]) else bad)("batched washing handles duplicates and order")

# renderer: fill / blur / pixelate, polygons, minimum strengths, fail-closed validation
from PIL import Image as _I
import random
random.seed(7)
noise = _I.new("RGB", (200, 120)); noise.putdata([(random.randrange(256), random.randrange(256), random.randrange(256)) for _ in range(200 * 120)])
tri = {"pts": [[20, 20], [120, 30], [60, 100]], "mode": "fill", "color": "#ff0000", "strength": 5}
out = core.render(noise, [tri]); px, ref = out.load(), noise.load()
(ok if px[60, 50] == (255, 0, 0) and px[180, 100] == ref[180, 100] and px[10, 110] == ref[10, 110] else bad)("polygon fill: inside solid color, outside untouched")
pz = core.render(noise, [dict(tri, mode="pixelate", strength=1)])
nc = len(pz.crop((50, 40, 70, 60)).getcolors(100000))   # a 20x20 patch fully inside the triangle
(ok if nc <= 9 else bad)("pixelate: minimum block size enforced even at strength 1 (%d colors in a 20x20 patch)" % nc)
b1 = core.render(noise, [dict(tri, mode="blur", strength=1)])
var = lambda im: sum((a - b) ** 2 for a, b in zip(im.crop((50, 40, 80, 70)).convert("L").getdata(), [128] * 900)) / 900
(ok if var(b1) < var(noise) / 4 else bad)("blur: minimum radius enforced even at strength 1")
for badshape in ([{"pts": [[0, 0], [1, 1]], "mode": "fill"}], [{"pts": [[0, 0], [5, 0], [5, 5]], "mode": "evil"}],
                 [{"pts": [[0, 0], [5, 0], [float("nan"), 5]], "mode": "fill"}], [{"pts": [[0, 0], [5, 0], [5, 5]], "mode": "fill", "color": "red"}], "x"):
    try: core.render(noise, badshape); bad("malformed shape accepted: %r" % (badshape,))
    except core.UserError: pass
ok("malformed shapes raise (fail closed, never skipped)")
mb = core._merge_boxes([(0, 0, 10, 10), (2, 2, 12, 12), (100, 100, 110, 110)])
(ok if len(mb) == 2 else bad)("overlapping OCR boxes merge (%d)" % len(mb))
print("info faces available on this host:", core.faces_available())

# there is no web server any more (removed in 0.4.3): the CLI must not offer one
_sv = subprocess.run(PY + ["serve"], capture_output=True, text=True)
(ok if _sv.returncode != 0 else bad)("no `serve` command (no web server, no port)")
# ---- speed work (0.4.5): parallel chunk washing must give exactly the single-pass result (fake data only)
import random as _rnd
_rnd.seed(5)
_pem = lambda: "-----BEGIN RSA PRIVATE KEY-----\n" + "\n".join("MIIEowIBAAKCAQEA%040x" % _rnd.getrandbits(160) for _ in range(5)) + "\n-----END RSA PRIVATE KEY-----"
_blocks = [_pem,
           lambda: '{\n  "HostConfig": {\n    "Binds": [\n      "/home/jordan/data:/data:rw",\n\n      "/srv/x/app:/app"\n    ]\n  }\n}',
           lambda: "volumes:\n  - name: cache\n    hostPath:\n      path: /var/lib/jordan/cache\n",
           lambda: "Traceback (most recent call last):\n  File \"/home/jordan/app/main.py\", line 4\nValueError: bad user alice.example@example.com",
           lambda: "export API_KEY=\\\nsk-demo-0123456789abcdef0123456789",
           lambda: "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQ (unterminated)",
           lambda: ""]
_lines = []
while sum(map(len, _lines)) < 120_000:
    _lines.append(_rnd.choice(_blocks)() if _rnd.random() < 0.25 else "INFO user=u%d@example.com from 10.0.%d.%d" % (_rnd.randint(0, 999), _rnd.randint(0, 255), _rnd.randint(0, 255)))
_txt = "\n".join(_lines)
_pieces = core.split_safe(_txt, 1500)
(ok if len(_pieces) > 20 and "\n".join(_pieces) == _txt else bad)("safe split rejoins exactly (%d pieces)" % len(_pieces))
_spans, _pos, _inside = core._forbidden_spans(_txt), 0, 0
for _p in _pieces[:-1]:
    _j = _pos + len(_p); _inside += any(s <= _j < e for s, e in _spans); _pos = _j + 1
(ok if _inside == 0 else bad)("no cut inside a PEM key / Binds list / hostPath (%d)" % _inside)
_nxt = [_txt[_pos2 + 1:_pos2 + 2] for _pos2 in [sum(len(p) + 1 for p in _pieces[:k + 1]) - 1 for k in range(len(_pieces) - 1)]]
(ok if not any(c in " \t)]}," for c in _nxt) else bad)("no cut before an indented or closing line")
_orig_split, _orig_min = core.split_safe, core.PARALLEL_MIN
core.split_safe, core.PARALLEL_MIN = (lambda text, target: _orig_split(text, 1500)), 1
try:
    _a, _ia = core._sanitize_one(_txt)
    _b, _ib = core.sanitize_info(_txt)
finally:
    core.split_safe, core.PARALLEL_MIN = _orig_split, _orig_min
(ok if _ib.get("chunks", 0) > 20 and _a == _b and bool(_ia.get("flagged")) == bool(_ib.get("flagged")) else bad)(
    "parallel washing (%s chunks) == one pass, byte for byte" % _ib.get("chunks"))
# the engine's faster blacklist matcher == the straightforward algorithm (fake salt + fake terms; the real store is never read)
import hmac as _hmac
_eng = core.engine
_salt = b"fake-salt-for-tests"
_terms = ["alpha", "bravo charlie", "delta echo foxtrot", "Zoë Müller", "acme corp", "x9q", "straße"]
_H = set(_hmac.new(_salt, " ".join(_eng._WORD.findall(t.casefold())).encode(), "sha256").hexdigest() for t in _terms)
def _ref(text):
    toks = [(m.start(), m.end(), m.group().casefold()) for m in _eng._WORD.finditer(text)]
    spans, i = [], 0
    while i < len(toks):
        hit = 0
        for n in range(min(_eng.MAX_NGRAM, len(toks) - i), 0, -1):
            if n > 1 and "\n" in text[toks[i][1]:toks[i + n - 1][0]]:
                continue
            if _hmac.new(_salt, " ".join(t[2] for t in toks[i:i + n]).encode(), "sha256").hexdigest() in _H:
                hit = n; break
        if hit:
            spans.append((toks[i][0], toks[i + hit - 1][1])); i += hit
        else:
            i += 1
    out, pos = [], 0
    for s0, e0 in spans:
        out += [text[pos:s0], _eng.BLOCKED]; pos = e0
    return ("".join(out) + text[pos:]) if spans else text, len(spans)
_saved = _eng.load_blacklist
_eng.load_blacklist = lambda: (_salt, _H)
try:
    _voc = ["alpha", "Bravo", "charlie", "delta", "ECHO", "foxtrot", "zoë", "müller", "acme", "Corp", "x9q", "STRASSE", "straße", "golf", "42", "a_b", "\n", ", ", "İstanbul"]
    _mm = 0
    for _ in range(1500):
        _t = "".join(_rnd.choice(_voc) + _rnd.choice([" ", "", "\n", "\t", "."]) for _ in range(_rnd.randint(0, 50)))
        _mm += _ref(_t) != _eng.apply_blacklist(_t)
    (ok if _mm == 0 else bad)("engine blacklist matcher == reference algorithm on 1500 random texts (%d mismatches)" % _mm)
finally:
    _eng.load_blacklist = _saved

# ---- selection redactions with a chosen mask, and "redact nothing" (0.4.6)
core.block_reset()
(ok if core.norm_label("street name") == "STREET_NAME" and core.norm_label("9lives") == "X_9LIVES" and core.norm_label("") == "" else bad)("labels are normalised to <LIKE_THIS>")
core.block_add("Jordan Rivera", "name"); core.block_add("example.org", "domain"); core.block_add("hunter2", "")
_t = "Name: Jordan Rivera, mail jordan@example.org, pw hunter2, jordan rivera again"
_m, _mi = core.sanitize_info(_t, manual=True)
(ok if _m == "Name: <NAME>, mail jordan@<DOMAIN>, pw <BLOCKED>, <NAME> again" and _mi.get("manual") else bad)("redact nothing: only the user's selections apply (%r)" % _m)
_a, _ = core.sanitize_info(_t)
(ok if "<NAME>" in _a and "Jordan Rivera" not in _a and "jordan@" not in _a else bad)("auto mode: the engine runs AND the labelled selections apply")
(ok if [x["label"] for x in core.block_list()] == ["NAME", "DOMAIN", "BLOCKED"] else bad)("the redaction list reports each label")
core.block_add("Jordan Rivera", "person")
(ok if core.sanitize_info("Jordan Rivera", manual=True)[0] == "<PERSON>" else bad)("re-redacting a term changes its label")
core.block_remove("example.org")
(ok if core.sanitize_info("x example.org", manual=True)[0] == "x example.org" and len(core.block_list()) == 2 else bad)("removing one redaction")
_orig_split, _orig_min = core.split_safe, core.PARALLEL_MIN
core.split_safe, core.PARALLEL_MIN = (lambda text, target: _orig_split(text, 200)), 1
try:
    _big = "\n".join("line %d Jordan Rivera says hi" % i for i in range(400))
    _pb, _pi = core.sanitize_info(_big)
finally:
    core.split_safe, core.PARALLEL_MIN = _orig_split, _orig_min
(ok if _pi.get("chunks", 0) > 3 and _pb.count("<PERSON>") == 400 else bad)("labels reach the parallel workers (%s chunks)" % _pi.get("chunks"))
_big_m, _ = core.sanitize_info(_big + "\n" * 2_000_000, manual=True)
(ok if _big_m.count("<PERSON>") == 400 else bad)("redact nothing never runs the engine, even for big texts")
core.block_reset()
(ok if not core.block_list() else bad)("reset clears the selections and their labels")

print("\nRESULT:", "FAILURES" if FAILED else "all passed")
sys.exit(1 if FAILED else 0)
