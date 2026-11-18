#!/usr/bin/env python3
"""MASKED inventory of a Python sanitizer file. Parses with ast (never executes it) and prints STRUCTURE ONLY:
line numbers, rule shapes with literal words masked, call names. No string values are ever printed, and as a
final guard the output is refused if any string from the file would appear in it.

    python3 -I tools/inventory.py PATH
"""
import ast
import collections
import re
import sys

PLACEHOLDER = re.compile(r"^<[A-Z][A-Z0-9_]*>$")  # generic redaction tokens like <EMAIL>: safe and informative
REGEX_FUNCS = {"compile", "sub", "subn", "search", "match", "fullmatch", "findall", "finditer", "split"}


def mask_pattern(p):
    """Keep regex STRUCTURE (escapes, classes, quantifiers, groups); mask every literal alphabetic run >=2 and
    every literal digit run >=2 that is outside a character class or {quantifier}."""
    out, i, n = [], 0, len(p)
    while i < n:
        c = p[i]
        if c == "\\" and i + 1 < n:
            out.append(p[i:i + 2]); i += 2; continue
        if c == "[":
            j = i + 1
            if j < n and p[j] == "^": j += 1
            if j < n and p[j] == "]": j += 1
            while j < n and p[j] != "]":
                j += 2 if p[j] == "\\" else 1
            out.append(p[i:j + 1]); i = j + 1; continue
        if c == "{":
            j = p.find("}", i)
            if j != -1 and re.fullmatch(r"\{\d*,?\d*\}", p[i:j + 1]):
                out.append(p[i:j + 1]); i = j + 1; continue
        if c.isalpha():
            j = i
            while j < n and p[j].isalpha(): j += 1
            out.append("<lit:%d>" % (j - i) if j - i >= 2 else p[i:j]); i = j; continue
        if c.isdigit():
            j = i
            while j < n and p[j].isdigit(): j += 1
            out.append("<num:%d>" % (j - i) if j - i >= 2 else p[i:j]); i = j; continue
        out.append(c); i += 1
    return "".join(out)


def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr); node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def main(path):
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            child._p = parent
    docstrings = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant):
            docstrings.add(id(n.body[0].value))

    values, generic = [], set()
    funcs = [n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    classes = [n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    imports = sorted({a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} |
                     {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)})
    calls = collections.Counter(dotted(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call) and dotted(n.func))

    patterns, items, placeholders, other = [], [], collections.Counter(), 0
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Constant) and isinstance(n.value, str)) or id(n) in docstrings:
            continue
        v = n.value
        values.append(v)
        if PLACEHOLDER.match(v):
            placeholders[v] += 1
            continue
        par = n._p
        if isinstance(par, ast.JoinedStr):
            other += 1; continue
        if isinstance(par, ast.Call) and dotted(par.func).split(".")[-1] in REGEX_FUNCS and par.args and par.args[0] is n:
            m = mask_pattern(v)
            if m == v:
                generic.add(v)  # no literal text at all: pure structure, safe to print as-is
            patterns.append((n.lineno, dotted(par.func), m)); continue
        if isinstance(par, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
            g = par
            while g is not None and not isinstance(g, ast.Assign):
                g = getattr(g, "_p", None)
            tgt = ""
            if g is not None and g.targets and isinstance(g.targets[0], ast.Name):
                tgt = g.targets[0].id
            if re.search(r"[\\\[\](){}|+*?^$]", v):  # looks like a regex: show its masked STRUCTURE
                m = mask_pattern(v)
                if m == v:
                    generic.add(v)
                patterns.append((n.lineno, "rule:" + (tgt or type(par).__name__.lower()), m)); continue
            items.append((n.lineno, type(par).__name__.lower(), tgt)); continue
        if isinstance(par, ast.Assign) or isinstance(par, ast.keyword):
            items.append((n.lineno, "assigned-string", getattr(par.targets[0], "id", "") if isinstance(par, ast.Assign) else "")); continue
        other += 1

    out = []
    w = out.append
    w("MASKED INVENTORY (no string values are printed)")
    w("size: %d lines | functions: %d | classes: %d" % (src.count("\n") + 1, len(funcs), len(classes)))
    w("functions: " + ", ".join(sorted(set(funcs))))
    w("imports: " + ", ".join(i for i in imports if i))
    w("")
    w("CALLS (names only):")
    for name, cnt in sorted(calls.items()):
        w("  %s x%d" % (name, cnt))
    w("")
    w("REGEX RULES: %d (literal words masked as <lit:N>)" % len(patterns))
    for ln, fn, m in sorted(patterns):
        w("  L%-4d %-12s %s" % (ln, fn, m if len(m) <= 170 else m[:170] + "..."))
    w("")
    w("PLAIN STRING LITERALS IN CODE (candidates for personal terms; values hidden): %d" % len(items))
    by = collections.defaultdict(list)
    for ln, kind, tgt in sorted(items):
        by[(kind, tgt)].append(ln)
    for (kind, tgt), lns in by.items():
        w("  %-16s %-22s lines: %s" % (kind, tgt or "-", ",".join(map(str, lns))))
    w("")
    w("PLACEHOLDER TOKENS USED: " + ", ".join("%s x%d" % kv for kv in sorted(placeholders.items())))
    w("other/f-string/message strings: %d (not shown)" % other)
    text = "\n".join(out)

    # guard: refuse to print if any string value from the file would appear in the output. On a trip, report only
    # WHERE (section, source line) and the value's LENGTH, never the value.
    sections, cur = {}, "header"
    for ln in out:
        if ln.endswith(":") or ln.startswith(("CALLS", "REGEX", "PLAIN", "PLACEHOLDER")) or ln.startswith(("functions:", "imports:", "size:")):
            cur = ln.split(":")[0].split("(")[0].strip()
        sections.setdefault(cur, []).append(ln.lower())
    linemap = collections.defaultdict(list)
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings:
            linemap[n.value].append(n.lineno)
    trips = []
    for v in set(values) - generic:
        if len(v) >= 4 and not PLACEHOLDER.match(v):
            for sec, ls in sections.items():
                if sec == "PLACEHOLDER TOKENS USED":
                    continue  # prints only strings of the generic <NAME> form: by construction not a free-form value
                if any(v.lower() in l for l in ls):
                    trips.append((sec, len(v), sorted(set(linemap[v]))))
    if trips:
        print("INVENTORY WITHHELD: guard tripped (%d). Nothing printed. Where (values hidden):" % len(trips))
        for sec, ln_, lns in sorted(trips, key=lambda t: (t[0], t[2])):
            print("  section=%-22s value_length=%-3d source_lines=%s" % (sec, ln_, lns[:6]))
        return 3
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
