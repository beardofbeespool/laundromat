"""SUPPLEMENTAL rules applied AFTER the shared pii-guard engine.

The engine (~/.claude/pii-guard) is the single source of truth. These cover gaps found by testing
(SSN, phone, Luhn-valid card numbers, `pw=`-style secrets, names after "Name:"/"Dr"). Delete a rule
here once the engine handles it. Upstream candidates: move all of these into the engine.
"""
import re


def _luhn(s):
    d = [int(c) for c in s if c.isdigit()]
    if not 13 <= len(d) <= 19:
        return False
    t = 0
    for i, n in enumerate(reversed(d)):
        if i % 2:
            n *= 2
            n -= 9 if n > 9 else 0
        t += n
    return t % 10 == 0


EXTRA_RULES = [
    (re.compile(r"(?i)\b((?:pass(?:word|wd|phrase)?|pwd|pw|secret|token|api[_-]?key|apikey|"
                r"access[_-]?key|auth(?:orization)?|credential)s?\s*[:=]\s*)(\"[^\"\n]+\"|'[^'\n]+'|\S+)"),
     r"\1<SECRET>"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 <SECRET>"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "<PRIVATE_KEY>"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "<SECRET>"),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|"
                r"AIza[0-9A-Za-z_-]{30,})\b"), "<SECRET>"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "<SECRET>"),
    (re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b"), "<MAC>"),
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"), "<UUID>"),
    (re.compile(r"(?<![\w/])(/home|/Users)/(?!<)[^/\s]+"), r"\1/<USER>"),
    (re.compile(r"(?<!\d)\d{3}[- ]\d{2}[- ]\d{4}(?!\d)"), "<SSN>"),
    (re.compile(r"(?i)\b(ssn|social security(?: number)?)\s*(?:#|no\.?|number)?\s*[:=]?\s*\d{9}\b"), r"\1 <SSN>"),
    (re.compile(r"(?<![\w.])(?:\+\d{1,3}[ .-]?)?(?:\(\d{3}\)\s?|\d{3}[ .-])\d{3}[ .-]\d{4}(?!\d)"), "<PHONE>"),
    (re.compile(r"(?<![\d.])(?:\d[ -]?){12,18}\d(?![\d.])"),
     lambda m: "<CARD>" if _luhn(m.group(0)) else m.group(0)),
    # host names: 3+ labels ending in a real TLD (x.y.net, incl. reverse-DNS names), or any name under a private TLD (nas.local).
    # Two-label public names (google.com) are left alone on purpose; add specific ones to the blacklist if they matter.
    (re.compile(r"(?<![\w@.-])(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.){2,}"
                r"(?:com|net|org|edu|gov|mil|int|io|co|dev|app|xyz|info|biz|me|us|uk|de|fr|nl|ru|cn|jp|in|au|ca|eu|ch|se|no|es|it|br|tv|cc|"
                r"online|site|cloud|tech|arpa)(?![\w-])", re.I), "<HOST>"),
    (re.compile(r"(?<![\w@.-])(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+"
                r"(?:local|lan|home|internal|corp|localdomain|intranet)(?![\w-])", re.I), "<HOST>"),
    # names after a title or a "name:" label. One line only ([ \t], never \s), case-insensitive ONLY on the keyword.
    (re.compile(r"\b((?:Mr|Mrs|Ms|Miss|Dr|Dear)\.?[ \t]+)[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+)?"), r"\1<NAME>"),
    (re.compile(r"\b((?i:(?:full |first |last |user |customer |contact )?name)[ \t]*[:=][ \t]*)[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+)*"),
     r"\1<NAME>"),
]


def apply_extras(text, allow=()):
    """`allow` = the engine's SESSION_ALLOW terms: a match containing one is left untouched."""
    allow = [a for a in allow if a]
    for rx, rep in EXTRA_RULES:
        def sub(m, rep=rep):
            if any(a in m.group(0) for a in allow):
                return m.group(0)
            return rep(m) if callable(rep) else m.expand(rep)
        text = rx.sub(sub, text)
    return text
