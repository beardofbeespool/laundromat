"""Build-time downloader (stdlib only, run with `python3 -I`). Downloads into packaging/cache, verifies sha256.

  fetch.py python   -> python-build-standalone (CPython 3.13, x86_64 linux, install_only), checked against the release's SHA256SUMS
  fetch.py appimagetool -> appimagetool-x86_64.AppImage (no upstream checksum; sha256 printed for your records)
"""
import hashlib, json, os, re, sys, urllib.request

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")
UA = {"User-Agent": "laundromat-build"}


def get(url, binary=True):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        d = r.read()
    return d if binary else d.decode()


def save(url, name):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        print("downloading", name, flush=True)
        with open(path + ".part", "wb") as fh:
            fh.write(get(url))
        os.replace(path + ".part", path)
    return path


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def python():
    rel = json.loads(get("https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest", False))
    pat = re.compile(r"^cpython-3\.13\.\d+\+\d+-x86_64-unknown-linux-gnu-install_only\.tar\.gz$")
    asset = next((a for a in rel["assets"] if pat.match(a["name"])), None)
    sums = next((a for a in rel["assets"] if a["name"] == "SHA256SUMS"), None)
    if not asset or not sums:
        sys.exit("could not find the python-build-standalone asset or SHA256SUMS")
    want = None
    for line in get(sums["browser_download_url"], False).splitlines():
        h, _, n = line.partition("  ")
        if n.strip() == asset["name"]:
            want = h
    if not want:
        sys.exit("no checksum listed for " + asset["name"])
    path = save(asset["browser_download_url"], asset["name"])
    if sha(path) != want:
        os.remove(path)
        sys.exit("CHECKSUM MISMATCH for " + asset["name"])
    print("verified sha256", want[:16], "...", asset["name"])
    print(path)


def appimagetool():
    path = save("https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage",
                "appimagetool-x86_64.AppImage")
    os.chmod(path, 0o755)
    print("appimagetool sha256", sha(path))
    print(path)


if __name__ == "__main__":
    {"python": python, "appimagetool": appimagetool}[sys.argv[1]]()
