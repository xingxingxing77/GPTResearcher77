# -*- coding: utf-8 -*-
"""Phase 4b: copy frozen exam sets into outputs/考卷/ grouped by capability.

Copies only; original evaluation assets remain untouched.
"""
import os
import shutil
import json

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
OUT = os.path.join(ROOT, "outputs")
EXAM = os.path.join(OUT, "考卷")


def cp(src_abs, dst_abs):
    os.makedirs(os.path.dirname(dst_abs), exist_ok=True)
    with open(src_abs, "rb") as f:
        data = f.read()
    with open(dst_abs, "wb") as f:
        f.write(data)


def cptree(src_abs, dst_abs):
    for dp, dn, fn in os.walk(src_abs):
        relp = os.path.relpath(dp, src_abs)
        for f in fn:
            src = os.path.join(dp, f)
            dst = os.path.join(dst_abs, relp, f) if relp else os.path.join(dst_abs, f)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(src, "rb") as ff:
                data = ff.read()
            with open(dst, "wb") as ff:
                ff.write(data)


def main():
    n = 0
    # ---- 长期情景记忆
    ltm = os.path.join(OUT, "评测资产", "长期情景记忆", "v4", "frozen")
    root_files = {
        "v1": ("frozen_set_v1.json", "frozen_set_v1_manifest.json"),
        "v2": ("frozen_set_v2.json", "frozen_set_v2_manifest.json"),
    }
    for ver, fname in [
        ("v3", "frozen_set_v3.json"), ("v4", "frozen_set_v4.json"), ("v5", "frozen_set_v5.json"),
        ("v6", "frozen_set_v6.json"), ("v7", "frozen_set_v7.json"), ("v8", "frozen_set_v8.json"),
        ("w1", "frozen_set_w1.json"), ("m", "frozen_set_m.json"), ("q", "frozen_set_q.json"),
        ("q2", "frozen_set_q2.json"), ("draft", "frozen_set_draft.json"),
    ]:
        src = os.path.join(ltm, "work", fname)
        if not os.path.exists(src):
            print("MISSING exam set", src)
            continue
        cp(src, os.path.join(EXAM, "长期情景记忆", ver, fname))
        n += 1
        mfile = fname.replace(".json", "_manifest.json")
        msrc = os.path.join(ltm, mfile)
        if os.path.exists(msrc):
            cp(msrc, os.path.join(EXAM, "长期情景记忆", ver, mfile))
            n += 1
    for ver, pair in root_files.items():
        for fname in pair:
            src = os.path.join(ltm, fname)
            if os.path.exists(src):
                cp(src, os.path.join(EXAM, "长期情景记忆", ver, fname))
                n += 1

    # ---- 工作记忆
    wm_pairs = [
        ("标准卷", "标准卷"),
        ("形状卷/v1", "形状卷/v1"), ("形状卷/v2", "形状卷/v2"), ("形状卷/v3", "形状卷/v3"),
        ("形状卷/v4", "形状卷/v4"), ("形状卷/v5", "形状卷/v5"),
        ("部分覆盖卷/v1", "部分覆盖卷/v1"), ("部分覆盖卷/v2", "部分覆盖卷/v2"),
        ("部分覆盖卷/v3", "部分覆盖卷/v3"), ("部分覆盖卷/v4", "部分覆盖卷/v4"),
        ("部分覆盖卷/v5", "部分覆盖卷/v5"), ("部分覆盖卷/v5r2", "部分覆盖卷/v5r2"),
        ("长任务卷", "长任务卷"), ("领域卷", "领域卷"), ("拆分卷/v6", "拆分卷/v6"),
    ]
    for src_rel, dst_rel in wm_pairs:
        srcbase = os.path.join(OUT, "评测资产", "工作记忆", src_rel)
        for frozen_name in ("frozen", "frozen_holdout", "holdout"):
            src = os.path.join(srcbase, frozen_name)
            if os.path.exists(src):
                cptree(src, os.path.join(EXAM, "工作记忆", dst_rel, frozen_name))
                print("copied wm exam:", dst_rel, frozen_name)

    # ---- 短期对话记忆
    v3src = os.path.join(OUT, "验收证据", "plan105", "attempt_v3_state_robustness_fail")
    for relp in ["sessions_frozen.json", "authoring/sessions.json", "sessions.json"]:
        src = os.path.join(v3src, relp)
        if os.path.exists(src):
            cp(src, os.path.join(EXAM, "短期对话记忆", "v3", relp))
            n += 1
    v4src = os.path.join(OUT, "验收证据", "plan105", "evidence_186")
    for relp, dstn in [("sessions_frozen.json", "sessions_frozen.json"),
                       ("sessions.json", "sessions.json"),
                       ("inputs/frozen_tasks.json", "frozen_tasks.json")]:
        src = os.path.join(v4src, relp)
        if os.path.exists(src):
            cp(src, os.path.join(EXAM, "短期对话记忆", "v4", dstn))
            n += 1
    print("copied files:", n)

    # ---- README
    readme = """# outputs/考卷

本目录按**考察能力**存放冻结考卷（只读）。每份考卷：题量、冻结日期、SHA 与对应计划/证据见下文与各目录说明。
考卷内容逐字节不改；从评测资产目录复制而来，原文保留在 `../评测资产/` 下。

## 长期情景记忆

| 版本 | 文件 | 说明 |
|---|---|---|
| v8 | `长期情景记忆/v8/frozen_set_v8.json` + manifest | 300 题封存考卷，SHA-256 `23204d17…`，全尺寸考卷 |
| v7/v6/v5/v4/v3 | 各版本目录 | 历史冻结考卷，按 manifest 记录 |
| v1/v2 | 各版本目录 | 早期考卷 |
| w1/m/q/q2/draft | 各版本目录 | 单题/辅助/草稿批次 |

## 工作记忆

| 卷型 | 目录 | 说明 |
|---|---|---|
| 标准卷 | `工作记忆/标准卷/` | 原 wm_eval |
| 形状卷 | `工作记忆/形状卷/v1…v5/` | 不同题目结构的形状卷 |
| 部分覆盖卷 | `工作记忆/部分覆盖卷/v1…v5r2/` | 部分证据覆盖卷 |
| 长任务卷 | `工作记忆/长任务卷/`（含 holdout） | 长任务卷 |
| 领域卷 | `工作记忆/领域卷/`（含 holdout） | 领域卷 |
| 拆分卷 | `工作记忆/拆分卷/v6/` | 第六版拆分卷 |

## 短期对话记忆

| 版本 | 目录 | 说明 |
|---|---|---|
| v3 | `短期对话记忆/v3/` | 计划 105 v3 验收卷（SHA `a78def9c…`），来自证据 `plan105/attempt_v3_state_robustness_fail/` |
| v4 | `短期对话记忆/v4/` | 计划 105 v4 验收卷（SHA `cf49bcb1…`），来自证据 `plan105/evidence_186/` |

复制来源均为 `outputs/评测资产/` 或 `outputs/验收证据/` 下的原始只读文件。
"""
    with open(os.path.join(EXAM, "README.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(readme)
    print("README written")


main()
