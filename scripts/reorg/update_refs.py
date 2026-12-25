# -*- coding: utf-8 -*-
"""Phase 5: rewrite module imports, path strings and live docs to new locations.

Dry-run by default; pass --apply.
"""
import os
import sys
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

# module dotted-path renames (longest first)
MODULE_MAP = [
    ("multi_agents.legacy.ag2", "multi_agents.legacy.ag2"),
    ("backend.legacy.memory", "backend.legacy.memory"),
    ("retrieval.context_retriever", "retrieval.context_retriever"),
    ("stages.research_conductor", "stages.research_conductor"),
    ("stages.report_writer", "stages.report_writer"),
    ("stages.answer_gap_closure", "stages.answer_gap_closure"),
    ("context.context_model", "context.context_model"),
    ("memory.episodic_memory", "memory.episodic_memory_memory"),
    ("memory.bm25_scorer", "memory.bm25_scorer_scorer"),
    ("memory.lexical_profile", "memory.lexical_profile_profile"),
    ("memory.rank_fusion", "memory.rank_fusion"),
    ("memory.embedding_providers", "memory.embedding_providers"),
    ("memory.memory_models", "memory.memory_models"),
]

# file path renames (relative to repo root)
FILE_MAP = [
    ("gpt_researcher/stages/research_conductor.py", "gpt_researcher/stages/research_conductor.py"),
    ("gpt_researcher/stages/report_writer.py", "gpt_researcher/stages/report_writer.py"),
    ("gpt_researcher/stages/answer_gap_closure.py", "gpt_researcher/stages/answer_gap_closure.py"),
    ("gpt_researcher/context/context_model.py", "gpt_researcher/context/context_model.py"),
    ("gpt_researcher/retrieval/context_retriever.py", "gpt_researcher/retrieval/context_retriever.py"),
    ("gpt_researcher/memory/episodic_memory.py", "gpt_researcher/memory/episodic_memory.py"),
    ("gpt_researcher/memory/bm25_scorer.py", "gpt_researcher/memory/bm25_scorer.py"),
    ("gpt_researcher/memory/lexical_profile.py", "gpt_researcher/memory/lexical_profile.py"),
    ("gpt_researcher/memory/rank_fusion.py", "gpt_researcher/memory/rank_fusion.py"),
    ("gpt_researcher/memory/embedding_providers.py", "gpt_researcher/memory/embedding_providers.py"),
    ("gpt_researcher/memory/memory_models.py", "gpt_researcher/memory/memory_models.py"),
    ("multi_agents/legacy/ag2", "multi_agents/legacy/ag2"),
    ("backend/legacy/memory", "backend/legacy/memory"),
    ("tools/discord-bot", "tools/discord-bot"),
    ("tools/npm-package", "tools/npm-package"),
]

# outputs dir renames: old rel name -> new parts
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
    ("unified_verification", ["统一验证", "跨阶段验证"]),
    ("coexist_check", ["统一验证", "同开检查"]),
    ("context_acceptance_2026-11-02", ["验收交接", "上下文验收_2026-11-02"]),
    ("memory_acceptance_2026-11-04", ["验收交接", "记忆验收_2026-11-04"]),
    ("memory_handoff_2026-11-07", ["验收交接", "记忆交接_2026-11-07"]),
    ("frontend_screens_2026-12-16", ["验收交接", "前端截图_2026-12-16"]),
    ("qdrant_backup", ["备份保活", "qdrant_backup"]),
]

TEXT_EXTS = {".py", ".json", ".md", ".jsonl", ".toml", ".txt", ".bat", ".yml", ".mjs", ".js", ".tsx", ".ts", ".css"}


def selected_files():
    roots = ["gpt_researcher", "tests", "backend", "multi_agents", "scripts", "docs",
             "方案/知识库", "方案/任务栏", "方案/索引与归档", "方案/模板", "方案/代码审查", ".agent-handoff"]
    files = []
    for r in roots:
        base = os.path.join(ROOT, r)
        if not os.path.exists(base):
            continue
        for dp, dn, fn in os.walk(base):
            dn[:] = [d for d in dn if d not in ("__pycache__", "node_modules", ".next", "dist", "archive", "fixtures", "docs")]
            for f in fn:
                if os.path.splitext(f)[1] in TEXT_EXTS or f in ("README.md", "CNAME"):
                    files.append(os.path.join(dp, f))
    for f in ["AGENTS.md", "main.py", "cli.py", "langgraph.json", ".mcp.json", "docker-compose.yml",
              "Procfile", "Dockerfile", "Dockerfile.fullstack", ".env.example", "pyproject.toml",
              "requirements.txt", "README.md"]:
        p = os.path.join(ROOT, f)
        if os.path.exists(p):
            files.append(p)
    # live docs under 方案 root
    for f in ["方案/README.md", "方案/知识库/README.md"]:
        p = os.path.join(ROOT, f)
        if os.path.exists(p):
            files.append(p)
    return sorted(set(files))


def replace_all(text, old, new):
    return text.replace(old, new)


def transform(text):
    # special exam refs first (avoid landing on evaluation-asset path)
    text = replace_all(text, "outputs/考卷/长期情景记忆/v8/frozen_set_v8.json",
                       "outputs/考卷/长期情景记忆/v8/frozen_set_v8.json")
    text = replace_all(text, "outputs/考卷/工作记忆/部分覆盖卷/v5r2/frozen/tasks.json",
                       "outputs/考卷/工作记忆/部分覆盖卷/v5r2/frozen/tasks.json")
    for old, new in FILE_MAP:
        text = replace_all(text, old, new)
    for old, new in MODULE_MAP:
        text = replace_all(text, old, new)
    # outputs slash paths
    for old, new in OUT_MAP:
        text = replace_all(text, "outputs/" + old, "outputs/" + "/".join(new))
    # python list form: "outputs" / "评测资产" / "长期情景记忆" / "v4" ...
    for old, new in OUT_MAP:
        for q in ['"', "'"]:
            pat = f"{q}outputs{q} / {q}{old}{q}"
            rep = f"{q}outputs{q} / " + " / ".join(f"{q}{p}{q}" for p in new)
            text = replace_all(text, pat, rep)
    # planNN
    text = re.sub(r"outputs/plan(\d+)", lambda m: "outputs/验收证据/plan" + m.group(1), text)
    return text


def main():
    files = selected_files()
    apply = "--apply" in sys.argv
    changed = 0
    for p in files:
        try:
            text = open(p, encoding="utf-8").read()
        except Exception:
            continue
        new = transform(text)
        if new != text:
            changed += 1
            if apply:
                with open(p, "w", encoding="utf-8", newline="\n") as f:
                    f.write(new)
    print("files:", len(files), "changed:", changed, "applied" if apply else "(dry-run)")


main()
