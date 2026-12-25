# -*- coding: utf-8 -*-
"""Build a SHA-256 fingerprint manifest for every file under outputs/.

Usage: python -I scripts/reorg/manifest.py <root> <out.json>
"""
import hashlib
import json
import os
import sys


def metadata(p, st):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            chunk = f.read(1024 * 256)
            if not chunk:
                break
            h.update(chunk)
    return {"size": st.st_size, "sha256": h.hexdigest()}


def main():
    root = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    manifest = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            relp = os.path.relpath(full, root).replace(os.sep, "/")
            st = os.stat(full)
            manifest[relp] = metadata(full, st)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"root": root, "file_count": len(manifest), "files": manifest}, f,
                    ensure_ascii=False, indent=1)
    print("files:", len(manifest), "->", out)


main()
