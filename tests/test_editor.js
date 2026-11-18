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
process.exit(fail);
