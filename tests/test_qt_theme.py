"""Qt theme tests (pure string logic, no Qt needed). Run: python3 -I tests/test_qt_theme.py"""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qt_theme
FAILED = False
def check(c, m):
    global FAILED
    print(("ok   " if c else "FAIL ") + m)
    if not c: FAILED = True
html = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "laundromat.html")).read()
need = {"bg", "fg", "dim", "b0", "acc", "hot", "sel", "selfg", "frame", "r"}
check(set(qt_theme.PALETTES) == {"kvm", "navy", "phosphor", "amber"}, "the four page themes all have a Qt palette")
check(all(need <= set(p) for p in qt_theme.PALETTES.values()), "every palette defines every colour")
for name, p in qt_theme.PALETTES.items():
    s = qt_theme.qss(name)
    check(s.count("{") == s.count("}") and "%(" not in s and p["bg"] in s and p["sel"] in s and p["acc"] in s, "'%s' stylesheet is well-formed and uses its own colours" % name)
check(qt_theme.qss("nonsense") == qt_theme.qss("kvm"), "an unknown theme name falls back to kvm")
# the Qt palettes must match the CSS the page uses (so the dialogs really look like the page)
def norm(c):
    c = c.strip().lower()
    return "#" + "".join(ch * 2 for ch in c[1:]) if re.fullmatch(r"#[0-9a-f]{3}", c) else c   # #000 == #000000
mism = []
for name, p in qt_theme.PALETTES.items():
    blk = re.search(r'html\[data-theme="%s"\]\{(.*?)\}' % name, html, re.S).group(1)
    css = dict(re.findall(r"--([\w-]+):([^;]+)", blk))
    for key, var in (("bg", "bg"), ("fg", "fg"), ("dim", "dim"), ("b0", "b0"), ("acc", "acc"), ("hot", "hot"), ("sel", "sel-bg"), ("selfg", "sel-fg")):
        if norm(css.get(var, "")) != norm(p[key]):
            mism.append((name, key, css.get(var), p[key]))
check(not mism, "Qt palettes equal the page's CSS variables for all themes (%s)" % (mism[:2] or "no differences"))
check(qt_theme.title("save cleaned file") == "┤ save cleaned file ├", "window titles use the btop-style brackets")
check('"JetBrains Mono"' in qt_theme.qss("kvm") and "monospace" in qt_theme.qss("kvm"), "the same monospace font stack as the page")
print("\nRESULT:", "FAILURES" if FAILED else "all passed"); sys.exit(1 if FAILED else 0)
