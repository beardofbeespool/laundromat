"""Output-folder logic tests (native app). Run: python3 -I tests/test_outdir.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import outdir
FAILED = False
def check(c, m):
    global FAILED
    print(("ok   " if c else "FAIL ") + m)
    if not c: FAILED = True
t = tempfile.mkdtemp(); home = os.path.join(t, "home"); os.makedirs(os.path.join(home, "Pictures"))
photos = os.path.join(home, "Pictures", "Photos"); os.makedirs(photos)
trip = os.path.join(home, "Pictures", "trip"); os.makedirs(trip); a = os.path.join(trip, "a.jpg"); b = os.path.join(trip, "b.jpg")
open(a, "w").close(); open(b, "w").close()
z = os.path.join(home, "Pictures", "immich-20261118.zip"); open(z, "wb").close()
check(outdir.default_output_dir([photos], home) == photos + "-cleaned", "a dropped folder -> same name + '-cleaned' next to it")
check(outdir.default_output_dir([z], home) == os.path.join(home, "Pictures", "immich-20261118-cleaned"), "a single .zip -> <name>-cleaned next to it")
check(outdir.default_output_dir([a, b], home) == trip + "-cleaned", "loose files from one folder -> '<folder>-cleaned' beside that folder")
check(outdir.default_output_dir([], home) == os.path.join(home, "Pictures", "laundromat-cleaned"), "nothing known -> ~/Pictures/laundromat-cleaned")
os.rmdir(os.path.join(home, "Pictures", "Photos")); 
check(outdir.default_output_dir(["/nonexistent/x.jpg"], home) == os.path.join(home, "Pictures", "laundromat-cleaned"), "paths that do not exist are ignored")
hf = os.path.join(home, "x.jpg"); open(hf, "w").close()
check(outdir.default_output_dir([hf], home) == os.path.join(home, "Pictures", "laundromat-cleaned"), "files sitting directly in the home folder never produce '~-cleaned'")
check(outdir.safe_rel("../../etc/passwd") == "etc/passwd" and outdir.safe_rel("/a/./b//c.jpg") == "a/b/c.jpg" and outdir.safe_rel("..") == "file", "relative names cannot climb out (../, absolute paths removed)")
out = os.path.join(t, "out")
p1 = outdir.write_file(out, "library/2015/IMG.clean.jpg", b"one")
p2 = outdir.write_file(out, "library/2015/IMG.clean.jpg", b"two")
check(open(p1, "rb").read() == b"one" and open(p2, "rb").read() == b"two" and p1 != p2 and p2.endswith("IMG.clean (1).jpg"), "subfolders are created; an existing file is never overwritten (gets ' (1)')")
check(outdir.write_file(out, "../../evil.jpg", b"x").startswith(os.path.realpath(out)), "a ../ name still lands inside the output folder")
os.symlink(t, os.path.join(out, "link"))
try: outdir.write_file(out, "link/escape.jpg", b"x"); check(False, "symlink escape was allowed")
except ValueError: check(True, "a symlink inside the output folder cannot be used to escape it")
try: outdir.write_file("relative/dir", "a.jpg", b"x"); check(False, "relative folder accepted")
except ValueError: check(True, "a non-absolute output folder is refused")
import base64
check(open(outdir.write_file(out, "b64.bin", base64.b64encode(b"hello").decode()), "rb").read() == b"hello", "base64 payloads are decoded when written")
print("\nRESULT:", "FAILURES" if FAILED else "all passed"); sys.exit(1 if FAILED else 0)
