# -*- coding: utf-8 -*-
"""Verify every pre-refactor outputs file is either at its new path with the same SHA, or
listed for deletion; prints mismatches."""
import os
import json
import hashlib

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
OUT = os.path.join(ROOT, "outputs")


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main():
    pre = json.load(open(os.path.join(OUT, "归档", "指纹清单_重构前.json"), encoding="utf-8"))["files"]
    moves = json.load(open(os.path.join(OUT, "归档", "重构搬移映射.json"), encoding="utf-8"))["moves"]
    clean = json.load(open(os.path.join(OUT, "归档", "删除与留档清单.json"), encoding="utf-8"))
    deleted_dirs = set(clean["delete_runs"])
    deleted_files = set(clean["deletes_files"]) | set(clean["delete_logs"])

    def in_deleted(relp):
        if relp in deleted_files:
            return True
        for d in deleted_dirs:
            if relp.startswith(d + "/"):
                return True
        return False

    # map old outputs-relative -> new outputs-relative
    def mapped(relp):
        for old, new in moves:
            if not old.startswith("outputs/"):
                continue
            orel = old[len("outputs/"):]
            nrel = new[len("outputs/"):]
            if relp == orel:
                return nrel
            if relp.startswith(orel + "/"):
                return nrel + relp[len(orel):]
        return None

    mism = []
    missing = []
    checked = 0
    skipped_del = 0
    for relp, meta in pre.items():
        if relp.startswith("归档/"):
            continue
        if in_deleted(relp):
            skipped_del += 1
            continue
        nr = mapped(relp)
        if nr is None:
            nr = relp
        full = os.path.join(OUT, nr)
        if not os.path.exists(full):
            missing.append((relp, nr))
            continue
        checked += 1
        if sha(full) != meta["sha256"]:
            mism.append((relp, nr))
    print("checked:", checked, "deleted_skipped:", skipped_del,
          "missing:", len(missing), "sha_mismatch:", len(mism))
    for x in missing[:10]:
        print("MISS", x)
    for x in mism[:10]:
        print("MISM", x)


main()
