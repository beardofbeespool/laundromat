"""Design-language lint: docs/DESIGN.md is the rulebook, this enforces the parts a machine can check. Run: python3 -I tests/test_design.py

What it guards (see docs/DESIGN.md): every dialog is a titled panel with the main screen's anatomy, every border-title uses the ┤ ├ pair,
panels carry a semantic color class, hot letters are unique per dialog view, no browser-default controls or off-palette colors,
titles are lowercase, and the design document stays in sync with the theme tokens the page defines.
"""
import os, re, sys
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(ROOT, "laundromat.html"), encoding="utf-8").read()
DOC_PATH = os.path.join(ROOT, "docs", "DESIGN.md")
FAILED = False


def check(c, m):
    global FAILED
    print(("ok   " if c else "FAIL ") + m)
    if not c:
        FAILED = True


VOID = {"input", "br", "hr", "img", "meta", "link", "source", "col", "area", "base", "wbr"}


class Node:
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent, self.kids, self.parts = tag, dict(attrs), parent, [], []   # parts = text and child nodes IN ORDER

    @property
    def text(self):
        return "".join(x for x in self.parts if isinstance(x, str))

    @property
    def classes(self):
        return set((self.attrs.get("class") or "").split())

    def walk(self):
        yield self
        for k in self.kids:
            yield from k.walk()

    def alltext(self):
        return "".join(x if isinstance(x, str) else x.alltext() for x in self.parts)

    def up(self, tag):
        n = self.parent
        while n:
            if n.tag == tag:
                return n
            n = n.parent
        return None


class Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root", [], None)
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        n = Node(tag, attrs, self.cur)
        self.cur.kids.append(n)
        self.cur.parts.append(n)
        if tag not in VOID:
            self.cur = n

    def handle_endtag(self, tag):
        n = self.cur
        while n and n.tag != tag:
            n = n.parent
        if n and n.parent:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.parts.append(data)


body = HTML[HTML.index("<body>"):HTML.index("<script>\nwindow.addEventListener")]   # markup only (the script has no real tags)
tree = Tree()
tree.feed(body)
nodes = list(tree.root.walk())
dialogs = [n for n in nodes if n.tag == "dialog"]
check(len(dialogs) >= 4, "the page has its dialogs (%d found: %s)" % (len(dialogs), ", ".join(d.attrs.get("id", "?") for d in dialogs)))

# ---------- anatomy ----------
for d in dialogs:
    did = d.attrs.get("id", "?")
    check("lm" in d.classes, "#%s is dialog.lm" % did)
    dlgs = [n for n in d.walk() if "dlg" in n.classes and n.tag == "section"]
    check(len(dlgs) == 1 and {"panel", "p-b0"} <= dlgs[0].classes, "#%s holds ONE section.dlg.panel.p-b0" % did)
    ts = [k for k in (dlgs[0].kids if dlgs else []) if "t" in k.classes]
    check(len(ts) == 1, "#%s has its title in the border (.t directly under the panel)" % did)
    wraps = [n for n in d.walk() if "dlgwrap" in n.classes]
    check(wraps and all(any("dlgfoot" in k.classes for k in w.kids) and any("dlgbody" in k.classes for k in w.kids) for w in wraps),
          "#%s: every view has a .dlgbody and a .dlgfoot (actions never scroll away)" % did)
    check(not [n for n in d.walk() if re.fullmatch(r"h[1-6]", n.tag)], "#%s uses panel titles, not <h1-h6> headings" % did)
    bad_btn = [b for b in d.walk() if b.tag == "button" and not ({"act", "btn", "tb", "sw"} & b.classes)]
    check(not bad_btn, "#%s: every button is an .act row, a .btn, a .tb or a .sw swatch" % did)
    for p in d.walk():
        if p.tag == "section" and "panel" in p.classes and "dlg" not in p.classes:
            if not any(c.startswith("p-") for c in p.classes):
                check(False, "#%s: panel without a semantic p-* color class: %s" % (did, p.alltext().strip()[:30]))
                break
    else:
        check(True, "#%s: every inner panel has a semantic p-* color class" % did)

# ---------- border titles ----------
bad = []
lower_bad = []
for n in nodes:
    if n.tag == "div" and "t" in n.classes and n.parent and "panel" in n.parent.classes:
        raw_kids = [k for k in n.kids if k.tag == "i"]
        txt = n.alltext()
        if not (len(raw_kids) >= 2 and raw_kids[0].text == "┤" and raw_kids[-1].text == "├" and txt.strip().startswith("┤") and txt.strip().endswith("├")):
            bad.append(txt.strip()[:30])
        words = re.sub(r"[┤├]", "", re.sub(r"\bv__VERSION__\b", "", txt)).strip()
        if re.search(r"[A-Z]", words):
            lower_bad.append(words[:30])
check(not bad, "every border title is wrapped in the ┤ ├ pair %s" % bad)
check(not lower_bad, "every title is lowercase %s" % lower_bad)

# ---------- hot letters ----------
def hot_letters(root):
    keys = {}
    for h in root.walk():
        if "hk" in h.classes and len(h.alltext().strip()) == 1:
            holder = h.up("button") or h.up("label")
            if holder is not None and "t" not in {c for a in [h] for c in a.parent.classes}:
                keys.setdefault(h.alltext().strip().lower(), []).append(holder.attrs.get("id") or holder.alltext().strip()[:18])
    return keys

for d in dialogs:
    views = [w for w in d.walk() if "dlgwrap" in w.classes]
    for v in views:
        keys = hot_letters(v)
        dup = {k: v2 for k, v2 in keys.items() if len(v2) > 1}
        check(not dup, "#%s/%s: hot letters are unique %s" % (d.attrs.get("id"), v.attrs.get("id", "view"), dup if dup else "(%d)" % len(keys)))
# an editor tool letter is also a key; they must not collide with the footer's alt letters
ed = [d for d in dialogs if d.attrs.get("id") == "imgdlg"][0]
check(not {k: v for k, v in hot_letters(ed).items() if len(v) > 1}, "editor: tool letters and footer letters do not collide")
# the main screen's own hot letters stay unique too
main_acts = [n for n in nodes if n.tag == "button" and "act" in n.classes and not n.up("dialog")]
mk = {}
for b in main_acts:
    hk = [k for k in b.kids if "hk" in k.classes]
    if hk:
        mk.setdefault(hk[0].alltext().strip().lower(), []).append(b.attrs.get("id"))
check(not {k: v for k, v in mk.items() if len(v) > 1}, "main screen: action hotkeys are unique (%d)" % len(mk))

# ---------- CSS: only the theme's colors; browser-default controls are replaced ----------
css = HTML[HTML.index("<style>"):HTML.index("</style>")]
css_no_theme = "\n".join(l for l in css.splitlines() if not l.startswith("html[data-theme="))
ALLOWED_HEX = {"#fff", "#b02a37", "#ff4d4d", "#ff6b6b", "#ff8a80", "#161616", "#1d1d1d"}   # fixed alarm reds, white-on-red, the transparency checkerboard
hexes = set(m.lower() for m in re.findall(r"#[0-9a-fA-F]{3,8}\b", css_no_theme))
check(hexes <= ALLOWED_HEX, "no off-palette color literals outside the theme blocks %s" % sorted(hexes - ALLOWED_HEX))
check("appearance:none" in re.search(r"input\[type=checkbox\],input\[type=radio\]\{[^}]*\}", css).group(0), "checkboxes and radios are drawn as [x] / (•), not the browser's")
check('content:"[x]"' in css and "content:\"(\\2022)\"" in css, "[x] and (•) glyphs are defined")
check(re.search(r"\bselect\{appearance:none", css) is not None, "select is restyled")
check(re.search(r"input\[type=range\]\{appearance:none", css) is not None, "range sliders are restyled")
check(re.search(r"\[hidden\]\{display:none!important\}", css) is not None, "[hidden] always wins (views toggle with .hidden)")
check("prefers-reduced-motion" in css, "reduced motion is respected")
inline_colors = [m for m in re.findall(r'style="[^"]*(?:color|background)\s*:\s*#[0-9a-fA-F]{3,6}', body)]
sw = [b for b in nodes if b.tag == "button" and "sw" in b.classes]
check(len(inline_colors) == len(sw), "inline color styles exist only on the color swatches (%d == %d)" % (len(inline_colors), len(sw)))
check(re.search(r"font:13px/1\.45 \"JetBrains Mono\"", css) is not None, "the font stack/size is the documented one")
check(not re.search(r"\.(grp|gt|drow)\b", css), "old ad-hoc dialog classes (.grp .gt .drow) are gone")

# ---------- the editor must keep filling the window ----------
check(re.search(r"\.dlg\.ed\{height:calc\(100vh - 48px\)\}", css) is not None, "the editor dialog is as tall as the window")
check(re.search(r"#imgpad\{margin:auto;padding:20px", css) is not None, "the image sits centered in its stage with a buffer")
check("addEventListener(\"wheel\"" in HTML and "ResizeObserver" in HTML, "the editor zooms with the wheel and re-fits when the window resizes")

# ---------- the document is the source of truth ----------
check(os.path.exists(DOC_PATH), "docs/DESIGN.md exists")
if os.path.exists(DOC_PATH):
    doc = open(DOC_PATH, encoding="utf-8").read()
    kvm = re.search(r'html\[data-theme="kvm"\]\{(.*?)\}', HTML, re.S).group(1)
    tokens = re.findall(r"--([\w-]+):", kvm)
    missing = [t for t in tokens if "--" + t not in doc]
    check(not missing, "DESIGN.md documents every theme token %s" % missing)
    themes = re.findall(r'html\[data-theme="(\w+)"\]\{', HTML)
    check(all(t in doc for t in themes), "DESIGN.md names every theme %s" % themes)
    for cls in ("p-dirty", "p-clean", "p-stats", "p-win", "p-act", "p-con", "p-b0", "dlgbody", "dlgfoot", "dlgwrap", ".act", ".opt", ".hk", "┤", "├"):
        check(cls in doc, "DESIGN.md covers %s" % cls)
    for sec in ("anti-patterns", "checklist", "dialog anatomy", "qt windows", "wording"):
        check(sec in doc.lower(), "DESIGN.md has a '%s' section" % sec)

print("RESULT:", "FAILED" if FAILED else "all passed")
sys.exit(1 if FAILED else 0)
