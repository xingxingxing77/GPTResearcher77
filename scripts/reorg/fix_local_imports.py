# -*- coding: utf-8 -*-
"""Precisely rename only local (relative or gpt_researcher.*) import module names."""
import os
import re
import json
import subprocess

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

STG_MAP = {"researcher": "research_conductor", "writer": "report_writer", "closure": "answer_gap_closure"}
MEM_MAP = {"episodic": "episodic_memory", "bm25": "bm25_scorer", "lexical": "lexical_profile",
           "fusion": "rank_fusion", "embeddings": "embedding_providers", "models": "memory_models"}


def rework_import_line(ln, mp):
    m = re.match(r"(\s*)from (\S+) import (.+)$", ln.rstrip("\n"))
    if not m:
        return ln
    lead, mod, names = m.group(1), m.group(2), m.group(3)
    if not (mod.startswith(".") or mod.startswith("gpt_researcher.")):
        return ln
    for a, b in mp.items():
        mod = re.sub(r"\b" + a + r"\b", b, mod)
    # replace imported names list tokens (before optional " as alias" / comments)
    parts = names.split(" as ")
    head = parts[0]
    rest_alias = " as ".join(parts[1:]) if len(parts) > 1 else ""
    for a, b in mp.items():
        head = re.sub(r"\b" + a + r"\b", b, head)
    if rest_alias:
        names = head + " as " + rest_alias
    else:
        names = head
    return lead + "from " + mod + " import " + names + "\n"


def main():
    # restore from HEAD first (reads mapping)
    moves = json.load(open(os.path.join(ROOT, "outputs", "归档", "重构搬移映射.json"), encoding="utf-8"))["moves"]
    inv = {new: old for old, new in moves}
    for d in ["gpt_researcher/stages", "gpt_researcher/memory"]:
        base = os.path.join(ROOT, d)
        for f in sorted(os.listdir(base)):
            if not f.endswith(".py"):
                continue
            new = d + "/" + f
            old = inv.get(new, new)
            r = subprocess.run(["git", "-C", ROOT, "show", "HEAD:" + old], capture_output=True, text=True, encoding="utf-8")
            if r.returncode == 0:
                open(os.path.join(ROOT, new), "w", encoding="utf-8", newline="\n").write(r.stdout)
    # now precise import-only changes
    n = 0
    for d, mp in [("gpt_researcher/stages", STG_MAP), ("gpt_researcher/memory", MEM_MAP)]:
        base = os.path.join(ROOT, d)
        for f in sorted(os.listdir(base)):
            if not f.endswith(".py"):
                continue
            p = os.path.join(base, f)
            txt = open(p, encoding="utf-8", errors="ignore").read()
            out = []
            for ln in txt.splitlines(keepends=True):
                ls = ln.lstrip()
                if ls.startswith("from "):
                    out.append(rework_import_line(ln, mp))
                else:
                    out.append(ln)
            new = "".join(out)
            if new != txt:
                open(p, "w", encoding="utf-8", newline="\n").write(new)
                n += 1
    print("import-only fixed files:", n)


main()
