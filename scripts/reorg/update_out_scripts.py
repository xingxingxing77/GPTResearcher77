# -*- coding: utf-8 -*-
"""Phase 5b: update path references & parents[] depth inside moved eval scripts.

Applies to .py files under outputs/评测资产 (evaluation assets only; evidence dirs stay read-only).
"""
import os
import sys
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
ASSET = os.path.join(ROOT, "outputs", "评测资产")

OUT_MAP = [
    ("memory_eval_v2", ["评测资产", "长期情景记忆", "v2"]),
    ("memory_eval_v3", ["评测资产", "长期情景记忆", "v3"]),
    ("memory_eval_v4", ["评测资产", "长期情景记忆", "v4"]),
    ("wm_eval_shapes_v2", ["评测资产", "工作记忆", "形状卷", "v2"]),
    ("wm_eval_shapes_v3", ["评测资产", "工作记忆", "形状卷", "v3"]),
    ("wm_eval_shapes_v4", ["评测资产", "工作记忆", "形状卷", "v4"]),
    ("wm_eval_shapes_v5", ["评测资产", "工作记忆", "形状卷", "v5"]),
    ("wm_eval_shapes", ["评测资产", "工作记忆", "形状卷", "v1"]),
    ("wm_eval_partial_v5r2", ["评测资产", "工作记忆", "部分覆盖卷", "v5r2"]),
    ("wm_eval_partial_v1", ["评测资产", "工作记忆", "部分覆盖卷", "v1"]),
    ("wm_eval_partial_v2", ["评测资产", "工作记忆", "部分覆盖卷", "v2"]),
    ("wm_eval_partial_v3", ["评测资产", "工作记忆", "部分覆盖卷", "v3"]),
    ("wm_eval_partial_v4", ["评测资产", "工作记忆", "部分覆盖卷", "v4"]),
    ("wm_eval_partial_v5", ["评测资产", "工作记忆", "部分覆盖卷", "v5"]),
    ("wm_eval_long", ["评测资产", "工作记忆", "长任务卷"]),
    ("wm_eval_domains", ["评测资产", "工作记忆", "领域卷"]),
    ("wm_eval_split_v6", ["评测资产", "工作记忆", "拆分卷", "v6"]),
    ("wm_eval", ["评测资产", "工作记忆", "标准卷"]),
]

MODULE_MAP = [
    ("context.retriever", "retrieval.context_retriever"),
    ("stages.researcher", "stages.research_conductor"),
    ("stages.writer", "stages.report_writer"),
    ("stages.closure", "stages.answer_gap_closure"),
    ("context.model", "context.context_model"),
    ("memory.episodic", "memory.episodic_memory"),
    ("memory.bm25", "memory.bm25_scorer"),
    ("memory.lexical", "memory.lexical_profile"),
    ("memory.fusion", "memory.rank_fusion"),
    ("memory.embeddings", "memory.embedding_providers"),
    ("memory.models", "memory.memory_models"),
]


def inverse_old_rel(current_rel):
    """current_rel like outputs/评测资产/... -> try to map back to an old rel."""
    for old, parts in OUT_MAP:
        prefix = "输出".join([])  # noqa
        newprefix = "outputs/" + "/".join(parts) + "/"
        if current_rel.startswith(newprefix):
            return "outputs/" + old + "/" + current_rel[len(newprefix):], len(parts) - 1
    # also exact dir files
    return None, 0


def transform(text, delta, level):
    for old, parts in OUT_MAP:
        text = text.replace("outputs/" + old, "outputs/" + "/".join(parts))
        for q in ['"', "'"]:
            pat = f"{q}outputs{q} / {q}{old}{q}"
            rep = f"{q}outputs{q} / " + " / ".join(f"{q}{p}{q}" for p in parts)
            text = text.replace(pat, rep)
    text = re.sub(r"outputs/plan(\d+)", lambda m: "outputs/验收证据/plan" + m.group(1), text)
    for old, new in MODULE_MAP:
        text = text.replace(old, new)
    if delta:
        def fix(m):
            return "parents[" + str(int(m.group(1)) + delta) + "]"
        text = re.sub(r"parents\[(\d+)\]", fix, text)
    return text


def main():
    files = []
    for dp, dn, fn in os.walk(ASSET):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in fn:
            if f.endswith(".py"):
                files.append(os.path.join(dp, f))
    apply = "--apply" in sys.argv
    changed = 0
    for p in files:
        cur = os.path.relpath(p, ROOT).replace(os.sep, "/")
        oldrel, extra = inverse_old_rel(cur)
        if not oldrel:
            print("SKIP (not mapped):", cur)
            continue
        oldsegs = len(oldrel.split("/"))
        newsegs = len(cur.split("/"))
        delta = newsegs - oldsegs
        try:
            txt = open(p, encoding="utf-8").read()
        except Exception:
            continue
        new = transform(txt, delta, extra)
        if new != txt:
            changed += 1
            if apply:
                with open(p, "w", encoding="utf-8", newline="\n") as f:
                    f.write(new)
    print("eval py files:", len(files), "changed:", changed, "applied" if apply else "(dry-run)")


main()
