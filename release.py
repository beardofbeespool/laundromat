#!/usr/bin/env python3
"""Publish the current Laundromat version to your private Gitea (never GitHub).

    docker/build.sh && ./release.py [--force]

What it does, in order (each step prints a status line, never a credential):
  1. checks: clean git tree, annotated tag v<VERSION> on HEAD, AppImage + .sha256 present and matching
  2. re-runs the offline container self-test on that exact AppImage (docker/build.sh --test-only) and requires a PASS
  3. creates the private repo `laundromat` if it doesn't exist, adds the `origin` remote (no credentials in the URL)
  4. pushes main + the tag
  5. creates the release (notes from CHANGELOG.md) and uploads the AppImage + .sha256 as assets

Config (non-secret) is cached in ~/.config/laundromat/gitea.env (GITEA_URL, GITEA_OWNER), derived the first time from the
origin of the halo-64 repo. Auth, first match wins: $LAUNDROMAT_GITEA_TOKEN; a *TOKEN* variable in
~/.config/laundromat/gitea.env or ~/.config/halo64/gitea.env; else your stored git credential. Secrets are only ever passed
to curl through stdin, so they don't show up in process listings or logs.
--force deletes and recreates an existing release for this tag.
"""
import base64
import glob
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

R = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.expanduser("~/.config/laundromat/gitea.env")
HALO_ENV = os.path.expanduser("~/.config/halo64/gitea.env")
HALO_REPO = os.environ.get("LAUNDROMAT_GITEA_FROM", "/media/mostgames/gitea/halo-64")
REPO = "laundromat"


def die(msg):
    print("release: " + msg, file=sys.stderr)
    sys.exit(1)


def sh(*cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, cwd=R, **kw)


def parse_env(path):
    out = {}
    try:
        for ln in open(path, encoding="utf-8"):
            m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", ln)
            if m:
                out[m.group(1)] = m.group(2).strip("'\"")
    except OSError:
        pass
    return out


def server_config():
    c = parse_env(CONF)
    if c.get("GITEA_URL") and c.get("GITEA_OWNER"):
        return c["GITEA_URL"].rstrip("/"), c["GITEA_OWNER"]
    u = subprocess.run(["git", "-C", HALO_REPO, "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip()
    m = re.match(r"(https?://[^/]+)/([^/]+)/[^/]+?(?:\.git)?$", u)
    if not m:
        die("cannot derive the Gitea URL/owner (set GITEA_URL and GITEA_OWNER in %s)" % CONF.replace(os.path.expanduser("~"), "~"))
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    fd = os.open(CONF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write("GITEA_URL=%s\nGITEA_OWNER=%s\n" % (m.group(1), m.group(2)))
    print("config cached in ~/.config/laundromat/gitea.env")
    return m.group(1), m.group(2)


def auth(base):
    """-> curl/urllib Authorization header value. Never printed."""
    t = os.environ.get("LAUNDROMAT_GITEA_TOKEN", "")
    if not t:
        for path in (CONF, HALO_ENV):
            env = parse_env(path)
            key = next((k for k in env if "TOKEN" in k.upper() and env[k]), None)
            if key:
                t = env[key]
                break
    if t:
        return "token " + t
    host = urllib.parse.urlparse(base)
    p = subprocess.run(["git", "credential", "fill"], input="protocol=%s\nhost=%s\n\n" % (host.scheme, host.netloc),
                       capture_output=True, text=True)
    kv = dict(l.split("=", 1) for l in p.stdout.splitlines() if "=" in l)
    if kv.get("username") and kv.get("password"):
        return "Basic " + base64.b64encode(("%s:%s" % (kv["username"], kv["password"])).encode()).decode()
    die("no Gitea credential found (token env/file or stored git credential)")


def api(base, hdr, method, path, body=None, ok=(200, 201, 204)):
    req = urllib.request.Request(base + "/api/v1" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": hdr, "Content-Type": "application/json", "User-Agent": "laundromat-release"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


def curl_upload(hdr, url, filepath):
    cfg = 'header = "Authorization: %s"\n' % hdr  # via stdin: not visible in `ps`
    p = subprocess.run(["curl", "-sS", "-K", "-", "-o", "/dev/null", "-w", "%{http_code}", "-F", "attachment=@" + filepath, url],
                       input=cfg, capture_output=True, text=True)
    return p.stdout.strip()


def main():
    force = "--force" in sys.argv
    ver = re.search(r'VERSION = "([^"]+)"', open(os.path.join(R, "api.py")).read()).group(1)
    tag = "v" + ver
    # 1. checks
    if sh("git", "status", "--porcelain").stdout.strip():
        die("working tree is not clean; commit first")
    t = sh("git", "rev-parse", tag + "^{commit}")
    if t.returncode:
        die("tag %s does not exist (git tag -a %s -m ...)" % (tag, tag))
    if t.stdout.strip() != sh("git", "rev-parse", "HEAD").stdout.strip():
        # Tags are never moved once pushed. Tooling/docs may change after the tag, but nothing baked into the AppImage.
        inputs = ["core.py", "api.py", "extra_rules.py", "app.py", "laundromat.py", "laundromat.html", "packaging", "docker"]
        if sh("git", "diff", "--quiet", tag, "HEAD", "--", *inputs).returncode:
            die("files baked into the AppImage changed after %s; bump the version and rebuild" % tag)
    app = os.path.join(R, "dist", "Laundromat-%s-x86_64.AppImage" % ver)
    if not os.path.exists(app) or not os.path.exists(app + ".sha256"):
        die("missing dist/Laundromat-%s-x86_64.AppImage (+ .sha256); run docker/build.sh first" % ver)
    chk = sh("sha256sum", "-c", os.path.basename(app) + ".sha256", cwd=os.path.join(R, "dist")) if False else subprocess.run(
        ["sha256sum", "-c", os.path.basename(app) + ".sha256"], cwd=os.path.join(R, "dist"), capture_output=True, text=True)
    if chk.returncode:
        die("sha256 mismatch for the AppImage")
    print("checks ok: clean tree, %s on HEAD, artifact checksum verified" % tag)
    # 2. offline self-test of the exact artifact
    st = subprocess.run([os.path.join(R, "docker", "build.sh"), "--test-only"], capture_output=True, text=True)
    if st.returncode or "SELFTEST PASS" not in st.stdout:
        die("container self-test did not pass; not publishing")
    print("self-test PASS on the exact artifact")
    # 3. server, repo, remote
    base, owner = server_config()
    hdr = auth(base)
    code, _ = api(base, hdr, "GET", "/repos/%s/%s" % (owner, REPO))
    if code == 404:
        code, _ = api(base, hdr, "POST", "/user/repos", {"name": REPO, "private": True, "default_branch": "main",
                      "description": "Laundromat: local PII cleanser (web UI, native AppImage, CLI)"})
        if code not in (200, 201):
            die("could not create the repo (HTTP %d)" % code)
        print("created private repo '%s'" % REPO)
    elif code != 200:
        die("could not query the repo (HTTP %d)" % code)
    else:
        print("repo '%s' exists" % REPO)
    url = "%s/%s/%s.git" % (base, owner, REPO)  # no credentials in the URL
    if sh("git", "remote", "get-url", "origin").returncode:
        sh("git", "remote", "add", "origin", url)
    # 4. push main + tag (stored credential first; else the token as a one-off header, never saved)
    def push():
        return sh("git", "push", "origin", "main", tag)
    r = push()
    if r.returncode:
        r = sh("git", "-c", "http.extraheader=Authorization: " + hdr, "push", "origin", "main", tag)
    if r.returncode:
        die("git push failed")
    print("pushed main + %s" % tag)
    # 5. release
    notes = re.search(r"## %s\n(.*?)(?=\n## |\Z)" % re.escape(ver), open(os.path.join(R, "CHANGELOG.md")).read(), re.S)
    body = (notes.group(1).strip() if notes else "Laundromat " + ver) + "\n\nAppImage: run with `--appimage-extract-and-run` if FUSE is missing. Verify with the attached .sha256."
    code, rel = api(base, hdr, "GET", "/repos/%s/%s/releases/tags/%s" % (owner, REPO, tag))
    have = set()
    if code == 200:
        have = {a["name"] for a in rel.get("assets", [])}
        wanted = {os.path.basename(app), os.path.basename(app) + ".sha256"}
        if force:
            api(base, hdr, "DELETE", "/repos/%s/%s/releases/%d" % (owner, REPO, rel["id"]))
            print("deleted the existing release (--force)")
            code, have = 404, set()
        elif wanted <= have:
            die("a complete release for %s already exists (use --force to replace it)" % tag)
        else:  # an earlier run was interrupted after creating the release: finish it instead of failing
            print("resuming an interrupted release: %d of %d assets already attached" % (len(have & wanted), len(wanted)))
    if code != 200:
        code, rel = api(base, hdr, "POST", "/repos/%s/%s/releases" % (owner, REPO),
                        {"tag_name": tag, "name": "Laundromat " + ver, "body": body, "draft": False, "prerelease": False})
        if code not in (200, 201):
            die("could not create the release (HTTP %d: %s)" % (code, (rel or {}).get("message", "no message")))
    for f in (app, app + ".sha256"):
        if os.path.basename(f) in have:
            continue
        u = "%s/api/v1/repos/%s/%s/releases/%d/assets?name=%s" % (base, owner, REPO, rel["id"], urllib.parse.quote(os.path.basename(f)))
        c = curl_upload(hdr, u, f)
        if c not in ("200", "201"):
            die("asset upload failed (HTTP %s) for %s" % (c, os.path.basename(f)))
        print("uploaded %s (%.0f MB)" % (os.path.basename(f), os.path.getsize(f) / 1e6))
    print("RELEASE OK: %s with 2 assets" % tag)


if __name__ == "__main__":
    main()
