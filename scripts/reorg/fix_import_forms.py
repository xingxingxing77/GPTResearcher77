# -*- coding: utf-8 -*-
"""Fix `from gpt_researcher.<pkg> import <renamed>` import-name forms."""
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

MAPS = {
    "memory": {"episodic": "episodic_memory", "bm25": "bm25_scorer", "lexical": "lexical_profile",
               "fusion": "rank_fusion", "embeddings": "embedding_providers", "models": "memory_models"},
    "stages": {"writer": "report_writer", "closure": "answer_gap_closure", "researcher": "research_conductor"},
    "context": {"model": "context_model"},
}


def fix_line(line):
    stripped = line.lstrip()
    lead = line[: len(line) - len(stripped)]
    m = re.match(r"from gpt_researcher\.(\w+) import (.+)$", stripped.rstrip("\n"))
    if not m:
        return line
    pkg, rest = m.group(1), m.group(2)
    mp = MAPS.get(pkg)
    if not mp:
        return line
    for a, b in mp.items():
        rest = re.sub(r"\b" + a + r"\b", b, rest)
    return lead + "from gpt_researcher." + pkg + " import " + rest + "\n"


def main():
    n = 0
    for root in ["tests", "gpt_researcher", "backend", "multi_agents", "scripts", "outputs/评测资产"]:
        base = os.path.join(ROOT, root)
        if not os.path.exists(base):
            continue
        for dp, dn, fn in os.walk(base):
            dn[:] = [d for d in dn if d != "__pycache__"]
            for f in fn:
                if not f.endswith(".py"):
                    continue
                p = os.path.join(dp, f)
                t = open(p, encoding="utf-8", errors="ignore").read()
                nl = "".join(fix_line(ln) for ln in t.splitlines(keepends=True))
                if nl != t:
                    open(p, "w", encoding="utf-8", newline="\n").write(nl)
                    n += 1
    print("import-form files fixed:", n)


main()
