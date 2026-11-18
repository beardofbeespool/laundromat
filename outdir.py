"""Where batch results go (native app). Pure functions, no Qt, so they are unit-tested.

default_output_dir: "-cleaned" next to the originals ("same name, same place").
safe_rel / unique_path / write_file: write below ONE chosen folder, never outside it (no '..', no absolute paths, no symlink escapes).
"""
import base64
import os


def default_output_dir(sources, home=None):
    """sources: absolute paths the user dropped/picked (files or folders). -> a folder path to create (not created here)."""
    home = home or os.path.expanduser("~")
    ps = [p.rstrip(os.sep) for p in sources if p and os.path.exists(p)]
    if ps:
        dirs = [p for p in ps if os.path.isdir(p)]
        if dirs:                                              # a folder was dropped/picked: Photos -> Photos-cleaned
            return dirs[0] + "-cleaned"
        if len(ps) == 1 and ps[0].lower().endswith(".zip"):   # export.zip -> export-cleaned
            return os.path.splitext(ps[0])[0] + "-cleaned"
        parents = {os.path.dirname(p) for p in ps}            # loose files: trip/*.jpg -> trip-cleaned (sibling folder)
        par = sorted(parents)[0]
        if len(parents) == 1 and par not in ("", os.sep, home):
            return par + "-cleaned"
        if par not in ("", os.sep, home) and len(parents) > 1:
            return par + "-cleaned"
    pics = os.path.join(home, "Pictures")
    return os.path.join(pics if os.path.isdir(pics) else home, "laundromat-cleaned")


def safe_rel(name):
    """A relative path that cannot escape its folder."""
    parts = [p for p in str(name).replace("\\", "/").split("/") if p and p not in (".", "..")]
    parts = [p.replace("\x00", "") for p in parts]
    return "/".join(parts) or "file"


def unique_path(path):
    base, ext = os.path.splitext(path)
    cand, n = path, 1
    while os.path.exists(cand):
        cand = "%s (%d)%s" % (base, n, ext)
        n += 1
    return cand


def write_file(folder, rel, data):
    """Write bytes to folder/rel (creating subfolders). Returns the real path. Raises ValueError if it would land outside folder."""
    if not folder or not os.path.isabs(folder):
        raise ValueError("no output folder chosen")
    os.makedirs(folder, exist_ok=True)
    root = os.path.realpath(folder)
    target = unique_path(os.path.join(root, *safe_rel(rel).split("/")))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if not os.path.realpath(os.path.dirname(target)).startswith(root):
        raise ValueError("refusing to write outside the output folder")
    with open(target, "wb") as fh:
        fh.write(data if isinstance(data, (bytes, bytearray)) else base64.b64decode(data))
    return target
