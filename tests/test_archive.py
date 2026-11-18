"""Archive (ZIP) stripping tests, CLI side. FAKE DATA ONLY. Run: python3 -I -W ignore tests/test_archive.py"""
import hashlib, io, json, os, subprocess, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import strip
FAILED = False
def check(c, m):
    global FAILED
    print(("ok   " if c else "FAIL ") + m)
    if not c: FAILED = True
src = open(os.path.join(HERE, "tests/test_strip.py")).read().split("src, orig_im, icc = make_jpeg()")[0]
ns = {"__name__": "helpers", "__file__": os.path.join(HERE, "tests/test_strip.py")}
exec(compile(src, "helpers", "exec"), ns)
d = tempfile.mkdtemp()
j1, _, _ = ns["make_jpeg"](orientation=6); j2, _, _ = ns["make_jpeg"](orientation=1, size=(200, 120))
zp = os.path.join(d, "immich-fake.zip")
with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("library/2015/10/IMG_0001.JPG", j1)
    z.writestr("library/2015/10/IMG_0002.jpg", j2)
    z.writestr("library/2015/IMG_0001.jpg", j1)               # same base name in another folder
    z.writestr("../../evil.jpg", j2)                           # zip-slip style name
    z.writestr("__MACOSX/library/._IMG_0001.jpg", b"resource fork junk")
    z.writestr("library/2015/10/IMG_0001.jpg.json", json.dumps({"gps": [41.9, -87.6]}))
    z.writestr("library/clip.mp4", b"\x00\x00\x00 ftypmp42 fake video with gps")
    z.writestr("library/phone.heic", b"\x00\x00\x00 ftypheic fake heic")
    z.writestr("library/empty-dir/", b"")
py = [sys.executable, "-I", os.path.join(HERE, "laundromat.py")]
r = subprocess.run(py + ["strip", zp, "--inspect"], capture_output=True, text=True)
check("4 photo(s)" in r.stdout and "3 other file(s)" in r.stdout and "1 junk file(s) ignored" in r.stdout, "inspect lists photos and other files in an archive (%s)" % r.stdout.strip().replace(d, "<dir>"))
r = subprocess.run(py + ["strip", zp], capture_output=True, text=True)
out = os.path.join(d, "immich-fake.clean.zip")
check(r.returncode == 0 and os.path.exists(out), "default: writes immich-fake.clean.zip next to the original (exit %d)" % r.returncode)
z = zipfile.ZipFile(out)
names = z.namelist()
check(z.testzip() is None, "output ZIP passes its CRC test")
check(len(names) == 4 and all(".clean." in n for n in names), "only the 4 photos are in the output, all renamed .clean.* (%s)" % names)
check(all(not strip.inspect(z.read(n))["found"] for n in names), "every photo in the output re-inspects completely clean")
check(not any(".." in n or n.startswith("/") for n in names) and "evil.clean.jpg" in names, "a ../../ name cannot escape: written as evil.clean.jpg at the root")
check("library/2015/10/IMG_0001.clean.jpg" in names and "library/2015/IMG_0001.clean.jpg" in names, "folder structure is kept; same base names in different folders do not collide")
check(not any(n.endswith((".json", ".mp4", ".heic")) or "MACOSX" in n for n in names), "sidecars, video, HEIC and __MACOSX junk are NOT in the output by default")
check("NOT in the output" in r.stdout and ".json" in r.stdout and ".mp4" in r.stdout and ".heic" in r.stdout and ".jpg x1" not in r.stdout and "ignored 1 bookkeeping" in r.stdout, "the summary names what was left out; junk is counted separately, not as a skipped photo")
sh = hashlib.sha256(open(zp, "rb").read()).hexdigest()
r2 = subprocess.run(py + ["strip", zp], capture_output=True, text=True)
check("EXISTS" in r2.stderr, "never overwrites an existing output without --force")
r3 = subprocess.run(py + ["strip", zp, "--include-other", "--force"], capture_output=True, text=True)
z3 = zipfile.ZipFile(out)
check(r3.returncode == 0 and "library/clip.mp4" in z3.namelist() and "library/2015/10/IMG_0001.jpg.json" in z3.namelist() and "UNCHANGED" in r3.stdout, "--include-other copies the other files UNCHANGED and says so")
check(z3.read("library/clip.mp4") == b"\x00\x00\x00 ftypmp42 fake video with gps", "included files are byte-identical to the originals")
check(hashlib.sha256(open(zp, "rb").read()).hexdigest() == sh, "the original archive is never modified")
bad = os.path.join(d, "broken.zip"); open(bad, "wb").write(b"PK\x03\x04 not really a zip")
r4 = subprocess.run(py + ["strip", bad], capture_output=True, text=True)
check(r4.returncode != 0 and "not a readable ZIP" in r4.stderr, "a corrupt .zip is rejected with a clear message")
print("\nRESULT:", "FAILURES" if FAILED else "all passed")
sys.exit(1 if FAILED else 0)
