# -*- coding: utf-8 -*-
"""Inspect top-level outputs clutter: task files, run dirs, scratch files."""
import os
from collections import Counter

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
OUT = os.path.join(ROOT, "outputs")

files = []
for dp, dn, fn in os.walk(OUT):
    dn[:] = [d for d in dn if d != "归档"]
    for f in fn:
        full = os.path.join(dp, f)
        relp = os.path.relpath(full, OUT).replace(os.sep, "/")
        files.append(relp)

top = [f for f in files if "/" not in f]
task = [f for f in top if f.startswith("task_")]
print("top files:", len(top), "task files:", len(task))
exts = Counter(os.path.splitext(f)[1] for f in task)
print("task exts:", dict(exts))

groups = {}
for f in task:
    base = f[: f.rfind(".")]
    groups.setdefault(base, []).append(f)
print("task groups:", len(groups))
sizes = Counter(len(v) for v in groups.values())
print("formats per group:", dict(sizes))

for d in sorted(x for x in os.listdir(OUT) if x.startswith("run_")):
    n = sum(1 for f in files if f.startswith(d + "/"))
    print("RUN", d[:50], n)
