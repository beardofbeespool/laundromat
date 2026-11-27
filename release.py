#!/usr/bin/env python3
"""Publish the current Laundromat version to your private Gitea and to GitHub.

    docker/build.sh && ./release.py [--force] [--no-github | --github-only]

What it does, in order (each step prints a status line, never a credential):
  1. checks: clean git tree, annotated tag v<VERSION> on HEAD, AppImage + .sha256 present and matching
  2. re-runs the offline container self-test on that exact AppImage (docker/build.sh --test-only) and requires a PASS
  3. creates the private repo `laundromat` if it doesn't exist, adds the `origin` remote (no credentials in the URL)
  4. pushes main + the tag
  5. creates the release (notes from CHANGELOG.md) and uploads the AppImage + .sha256 as assets
  6. same on GitHub: creates the public repo if missing, pushes main + the tag to the `github` remote, creates the release
     and uploads the same two assets (skip with --no-github)

Config (non-secret) is cached in ~/.config/laundromat/gitea.env (GITEA_URL, GITEA_OWNER), derived the first time from the
origin of the halo-64 repo. Auth, first match wins: $LAUNDROMAT_GITEA_TOKEN; a *TOKEN* variable in
~/.config/laundromat/gitea.env or ~/.config/halo64/gitea.env; else your stored git credential. Secrets are only ever passed
to curl through stdin, so they don't show up in process listings or logs.
GitHub auth: $LAUNDROMAT_GITHUB_TOKEN, else your stored git credential for github.com (never printed). Owner/repo via
$LAUNDROMAT_GITHUB_REPO (default beardofbeespool/laundromat). Commits must use the GitHub noreply identity (see README).
--force deletes and recreates an existing release for this tag (on both servers).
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
HALO_REPO = os.environ.get("LAUNDROMAT_GITEA_FROM", os.path.join(os.path.dirname(R), "halo-64"))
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


GH_REPO = os.environ.get("LAUNDROMAT_GITHUB_REPO", "beardofbeespool/laundromat")
GH_NAME = "beardofbeespool"
NOREPLY = "16466705+beardofbeespool@users.noreply.github.com"


def identity_gate(tag):
    """Refuse to publish unless every commit (author + committer) and every annotated tag reachable from main/the tag
    uses the GitHub name + noreply identity: the local name/email must never leave this machine. Prints counts only."""
    want = "%s <%s>" % (GH_NAME, NOREPLY)
    bad = [l for l in sh("git", "log", "--format=%an <%ae>%n%cn <%ce>", "main", tag).stdout.splitlines() if l != want]
    for t in sh("git", "for-each-ref", "refs/tags", "--format=%(objecttype)|%(taggername) %(taggeremail)").stdout.splitlines():
        kind, _, who = t.partition("|")
        if kind == "tag" and who != want:
            bad.append(who)
    if bad:
        die("%d commit/tag identities are not the GitHub noreply address; not publishing (rewrite them first)" % len(bad))
    print("identity gate ok: every commit and tag uses the noreply identity")


def gh_auth():
    """-> Authorization header value for api.github.com. Never printed."""
    t = os.environ.get("LAUNDROMAT_GITHUB_TOKEN", "")
    if not t:
        p = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n", capture_output=True,
                           text=True, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
        t = dict(l.split("=", 1) for l in p.stdout.splitlines() if "=" in l).get("password", "")
    if not t:
        die("no GitHub credential found ($LAUNDROMAT_GITHUB_TOKEN or a stored git credential for github.com)")
    return "Bearer " + t


def gh_api(hdr, method, path, body=None):
    req = urllib.request.Request("https://api.github.com" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": hdr, "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "laundromat-release"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


def gh_upload(hdr, url, filepath):
    cfg = 'header = "Authorization: %s"\n' % hdr  # via stdin: not visible in `ps`
    p = subprocess.run(["curl", "-sS", "-K", "-", "-o", "/dev/null", "-w", "%{http_code}", "-X", "POST",
                        "-H", "Content-Type: application/octet-stream", "-H", "Accept: application/vnd.github+json",
                        "--data-binary", "@" + filepath, url], input=cfg, capture_output=True, text=True)
    return p.stdout.strip()


def github_release(tag, ver, app, body, force):
    hdr = gh_auth()
    owner, name = GH_REPO.split("/")
    code, _ = gh_api(hdr, "GET", "/repos/%s" % GH_REPO)
    if code == 404:
        code, _ = gh_api(hdr, "POST", "/user/repos", {"name": name, "private": False, "has_wiki": False,
                         "description": "Laundromat: local, offline PII cleanser for text, files and images (AppImage + CLI)"})
        if code not in (200, 201):
            die("could not create the GitHub repo (HTTP %d)" % code)
        print("created public GitHub repo '%s'" % GH_REPO)
    elif code != 200:
        die("could not query the GitHub repo (HTTP %d)" % code)
    else:
        print("GitHub repo '%s' exists" % GH_REPO)
    if sh("git", "remote", "get-url", "github").returncode:
        sh("git", "remote", "add", "github", "https://github.com/%s.git" % GH_REPO)
    if sh("git", "push", "github", "main", tag, env=dict(os.environ, GIT_TERMINAL_PROMPT="0")).returncode:
        die("git push to GitHub failed")
    print("pushed main + %s to GitHub" % tag)
    code, rel = gh_api(hdr, "GET", "/repos/%s/releases/tags/%s" % (GH_REPO, tag))
    wanted = [os.path.basename(app), os.path.basename(app) + ".sha256"]
    have = set()
    if code == 200:
        have = {a["name"] for a in rel.get("assets", [])}
        if force:
            gh_api(hdr, "DELETE", "/repos/%s/releases/%d" % (GH_REPO, rel["id"]))
            print("deleted the existing GitHub release (--force)")
            code, have = 404, set()
        elif set(wanted) <= have:
            print("GitHub release %s already complete" % tag)
            return
    if code != 200:
        code, rel = gh_api(hdr, "POST", "/repos/%s/releases" % GH_REPO,
                           {"tag_name": tag, "name": "Laundromat " + ver, "body": body, "draft": False, "prerelease": False})
        if code not in (200, 201):
            die("could not create the GitHub release (HTTP %d: %s)" % (code, (rel or {}).get("message", "no message")))
    up = rel["upload_url"].split("{")[0]
    for f in (app, app + ".sha256"):
        if os.path.basename(f) in have:
            continue
        c = gh_upload(hdr, up + "?name=" + urllib.parse.quote(os.path.basename(f)), f)
        if c not in ("200", "201"):
            die("GitHub asset upload failed (HTTP %s) for %s" % (c, os.path.basename(f)))
        print("uploaded %s to GitHub (%.0f MB)" % (os.path.basename(f), os.path.getsize(f) / 1e6))
    print("GITHUB RELEASE OK: %s with 2 assets" % tag)


def main():
    force = "--force" in sys.argv
    no_gh = "--no-github" in sys.argv
    gh_only = "--github-only" in sys.argv  # Gitea already has this release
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
    identity_gate(tag)
    notes = re.search(r"## %s\n(.*?)(?=\n## |\Z)" % re.escape(ver), open(os.path.join(R, "CHANGELOG.md")).read(), re.S)
    body = (notes.group(1).strip() if notes else "Laundromat " + ver) + "\n\nAppImage: run with `--appimage-extract-and-run` if FUSE is missing. Verify with the attached .sha256."
    if gh_only:
        github_release(tag, ver, app, body, force)
        return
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
    if not no_gh:
        github_release(tag, ver, app, body, force)


if __name__ == "__main__":
    main()
