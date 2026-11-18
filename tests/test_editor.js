// Tests the ellipse resize logic taken straight from laundromat.html. Run: node tests/test_editor.js
const fs = require("fs"), path = require("path");
const html = fs.readFileSync(path.join(__dirname, "..", "laundromat.html"), "utf8");
const grab = (re) => { const m = html.match(re); if (!m) throw new Error("not found: " + re); return m[0]; };
const src = [grab(/const HN=\[[^\n]*\n/), grab(/function ellBox\(e\)\{[^\n]*\n/), grab(/function resizeEllipse\([\s\S]*?\n\}?\s*\n?(?=function ellipsePts)/)].join("\n");
const curImg = { w: 1000, h: 800 };
const resizeEllipse = new Function("curImg", src + "; return resizeEllipse;")(curImg);
let fail = 0; const ok = (c, m) => { console.log((c ? "ok   " : "FAIL ") + m); if (!c) fail = 1; };
const e0 = { cx: 200, cy: 200, rx: 50, ry: 100 };   // 100 wide x 200 tall, box 150..250 x 100..300
const near = (a, b) => Math.abs(a - b) < 1e-6;
let e = resizeEllipse(e0, 4 /*se*/, [350, 500], false);          // drag SE corner: anchored at NW (150,100)
ok(near(e.rx / e.ry, 0.5), "corner drag keeps the proportions (rx/ry = " + (e.rx / e.ry).toFixed(3) + ")");
ok(near(e.cx - e.rx, 150) && near(e.cy - e.ry, 100), "corner drag keeps the opposite corner fixed");
ok(e.rx > e0.rx && e.ry > e0.ry, "dragging outward makes it larger");
e = resizeEllipse(e0, 4, [160, 120], false);
ok(e.rx < e0.rx && e.ry < e0.ry && e.rx >= 3, "dragging inward makes it smaller (never below the minimum)");
e = resizeEllipse(e0, 3 /*e*/, [400, 999], false);               // east edge: stretch width only
ok(near(e.cy, e0.cy) && near(e.ry, e0.ry) && near(e.cx - e.rx, 150) && near(e.cx + e.rx, 400), "edge handle stretches one side only");
e = resizeEllipse(e0, 4, [350, 220], true);                      // shift on a corner = free stretch
ok(near(e.cx + e.rx, 350) && near(e.cy + e.ry, 220), "Shift on a corner stretches freely");
e = resizeEllipse(e0, 4, [5000, 5000], false);
ok(e.cx + e.rx <= 1000 + 1e-6 && e.cy + e.ry <= 800 + 1e-6, "cannot grow outside the image");
e = resizeEllipse(e0, 0 /*nw*/, [250, 300], false);
ok(e.rx >= 3 && e.ry >= 3, "dragging a corner through the opposite one keeps a valid minimum size");
if (fail) process.exitCode = 1;

// ---- multi-select helpers (pure functions taken from the page)
{
  const src2 = [grab(/function clampMove\([\s\S]*?\n  return[^\n]*\n/), grab(/function rangeIdx\([^\n]*\n/), grab(/function toggleIn\([^\n]*\n/)].join("\n");
  const { clampMove, rangeIdx, toggleIn } = new Function(src2 + "; return {clampMove, rangeIdx, toggleIn};")();
  let f2 = 0; const ok2 = (c, m) => { console.log((c ? "ok   " : "FAIL ") + m); if (!c) f2 = 1; };
  const A = { pts: [[10, 10], [50, 10], [50, 40], [10, 40]] }, B = { pts: [[100, 100], [140, 100], [140, 130]] };
  let m = clampMove([A, B], 20, 30, 1000, 800);
  ok2(m[0] === 20 && m[1] === 30, "group move passes through when inside the image");
  m = clampMove([A, B], -500, -500, 1000, 800);
  ok2(m[0] === -10 && m[1] === -10, "group move stops at the left/top edge of the union box");
  m = clampMove([A, B], 5000, 5000, 1000, 800);
  ok2(m[0] === 860 && m[1] === 670, "group move stops at the right/bottom edge of the union box");
  ok2(JSON.stringify(rangeIdx(5, 2)) === "[2,3,4,5]", "shift-click range works in either direction");
  ok2(JSON.stringify(toggleIn(new Set([1, 2]), 2)) === "[1]" && JSON.stringify(toggleIn(new Set([1]), 4)) === "[1,4]", "ctrl-click toggles membership");
  if (f2) process.exitCode = 1;
}

// ---- leftover outlining (markSuspects, from the page)
{
  const src3 = grab(/function markSuspects\([\s\S]*?\n  rules\.forEach[^\n]*\n/);
  const markSuspects = new Function(src3 + "; return markSuspects;")();
  let f3 = 0; const ok3 = (c, m) => { console.log((c ? "ok   " : "FAIL ") + m); if (!c) f3 = 1; };
  const em = markSuspects("mail someone@example.org now", "possible PII remained (email)");
  ok3(em.includes('<span class="sus">someone@example.org</span>'), "an email-shaped leftover is outlined when the engine says email");
  ok3(markSuspects("mail someone@example.org", "possible PII remained (IP address)") === "mail someone@example.org", "nothing is outlined for a category it was not told about");
  const ip = markSuspects("host 10.20.30.40 and &lt;IPV4&gt;", "possible PII remained (IP address)");
  ok3(ip.includes('<span class="sus">10.20.30.40</span>') && ip.includes("&lt;IPV4&gt;"), "an IP leftover is outlined, placeholders are left alone");
  if (f3) process.exitCode = 1;
}

// ---- ZIP writer (from the page): produce a zip with node, then let PYTHON's zipfile verify it
{
  const cp = require("child_process"), os = require("os"), fsx = require("fs"), pth = require("path");
  const src4 = [grab(/const CRC_T=[^\n]*\n/), grab(/function crc32\([^\n]*\n/), grab(/function safeZipPath\([^\n]*\n/), grab(/function makeZip\([\s\S]*?\n  return new Blob[^\n]*\n/)].join("\n");
  const { makeZip, safeZipPath } = new Function(src4 + "; return {makeZip, safeZipPath};")();
  let f4 = 0; const ok4 = (c, m) => { console.log((c ? "ok   " : "FAIL ") + m); if (!c) f4 = 1; };
  ok4(safeZipPath("../../etc/passwd") === "etc/passwd" && safeZipPath("/a/./b//c.jpg") === "a/b/c.jpg" && safeZipPath("..") === "file", "zip paths cannot escape the archive (../ and absolute paths removed)");
  const big = new Uint8Array(300000); for (let i = 0; i < big.length; i++) big[i] = (i * 31 + (i >> 8)) & 255;
  const blob = makeZip([{ name: "holiday/a.clean.jpg", bytes: big }, { name: "b.clean.png", bytes: new Uint8Array([1, 2, 3, 4, 5]) }, { name: "ünï/c.clean.jpg", bytes: new Uint8Array(0) }]);
  blob.arrayBuffer().then(ab => {
    const p = pth.join(os.tmpdir(), "lm_zip_test.zip"); fsx.writeFileSync(p, Buffer.from(ab));
    const py = "import zipfile,sys;z=zipfile.ZipFile(sys.argv[1]);bad=z.testzip();n=z.namelist();d=z.read('holiday/a.clean.jpg');print('BAD' if bad else 'OK',len(n),len(d),z.read('b.clean.png').hex(),n[2])";
    const r = cp.spawnSync("python3", ["-I", "-c", py, p], { encoding: "utf8" });
    const out = (r.stdout || "").trim();
    ok4(out.startsWith("OK 3 300000 0102030405 ünï/c.clean.jpg"), "python's zipfile opens the generated ZIP, CRCs pass, contents and UTF-8 names are exact (" + out + ")");
    if (f4) process.exitCode = 1;
  });
}

// ---- ZIP READER (from the page): archives written by PYTHON (stored + deflate, folders, UTF-8 names, empty file) must read back byte-exact
{
  const cp = require("child_process"), os = require("os"), fsx = require("fs"), pth = require("path"), crypto = require("crypto");
  const src5 = [grab(/async function readZipDir\([\s\S]*?\n  return out\}\n/), grab(/async function zipEntryBytes\([\s\S]*?unsupported ZIP compression method "\+en\.method\)\}\n/)].join("\n");
  const { readZipDir, zipEntryBytes } = new Function(src5 + "; return {readZipDir, zipEntryBytes};")();
  let f5 = 0; const ok5 = (c, m) => { console.log((c ? "ok   " : "FAIL ") + m); if (!c) f5 = 1; };
  const zp = pth.join(os.tmpdir(), "lm_read_test.zip");
  const py = `
import zipfile, hashlib, json, sys
z = zipfile.ZipFile(sys.argv[1], "w")
big = bytes((i * 31 + (i >> 8)) & 255 for i in range(250000))
txt = ("hello archive " * 5000).encode()
z.writestr("library/2015/IMG_0001.jpg", big, compress_type=zipfile.ZIP_STORED)
z.writestr("library/2015/notes.txt", txt, compress_type=zipfile.ZIP_DEFLATED)
z.writestr("ünï/日本.json", b'{"a": 1}', compress_type=zipfile.ZIP_DEFLATED)
z.writestr("empty.bin", b"", compress_type=zipfile.ZIP_STORED)
z.writestr("dir/", b"")
z.close()
print(json.dumps({n: hashlib.sha256(d).hexdigest() for n, d in {"library/2015/IMG_0001.jpg": big, "library/2015/notes.txt": txt, "ünï/日本.json": b'{"a": 1}', "empty.bin": b""}.items()}))`;
  const r = cp.spawnSync("python3", ["-I", "-c", py, zp], { encoding: "utf8" });
  const want = JSON.parse(r.stdout || "{}");
  (async () => {
    const file = new File([fsx.readFileSync(zp)], "t.zip");
    const ents = await readZipDir(file);
    ok5(ents.length === 5 && ents.filter(e => e.dir).length === 1, "reads the central directory of a Python-made ZIP (5 entries, 1 folder)");
    let all = true;
    for (const en of ents.filter(e => !e.dir)) {
      const u8 = await zipEntryBytes(file, en);
      all = all && crypto.createHash("sha256").update(u8).digest("hex") === want[en.name];
    }
    ok5(all, "stored AND deflated entries (incl. UTF-8 names and an empty file) extract byte-exact");
    ok5(Object.keys(want).every(n => ents.some(e => e.name === n)), "UTF-8 entry names are decoded correctly");
    try { await readZipDir(new File([new Uint8Array(100)], "x.zip")); ok5(false, "garbage accepted"); } catch (e) { ok5(/not a readable ZIP/.test(e.message), "a file that is not a ZIP gets a clear error"); }
    if (f5) process.exitCode = 1;
  })();
}
