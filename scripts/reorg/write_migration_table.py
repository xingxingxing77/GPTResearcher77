# -*- coding: utf-8 -*-
"""Phase 6: build 方案/索引与归档/目录迁移对照表.md from the reorg records."""
import os
import json

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def row(a, b):
    return "| `" + a + "` | `" + b + "` |\n"


def main():
    moves = json.load(open(os.path.join(ROOT, "outputs", "归档", "重构搬移映射.json"), encoding="utf-8"))["moves"]
    clean = json.load(open(os.path.join(ROOT, "outputs", "归档", "删除与留档清单.json"), encoding="utf-8"))

    lines = []
    lines.append("# 目录迁移对照表（2026-12-26）\n")
    lines.append("> 本表记录 2026-12-26 全仓目录归类重构的旧路径→新路径、删除与留档清单。历史报告与旧证据里的旧路径可按本表查新位置；当前目录说明见 [05-当前架构与数据流](../知识库/05-当前架构与数据流.md) 与各目录 README。\n")

    lines.append("\n## 一、代码库与测试搬移\n")
    lines.append("| 旧路径 | 新路径 |\n|---|---|\n")
    for old, new in moves:
        if old.startswith("outputs/"):
            continue
        lines.append(row(old, new))

    lines.append("\n## 二、outputs 目录搬移\n")
    lines.append("| 旧路径 | 新路径 |\n|---|---|\n")
    for old, new in moves:
        if (old.startswith("outputs/") and old.count("/") == 1
                and not old.startswith("outputs/plan")
                and not old.startswith("outputs/run_")
                and not old.startswith("outputs/task_")):
            lines.append(row(old + "/", new + "/"))
    plan_olds = [o for o, n in moves if o.startswith("outputs/plan")]
    if plan_olds:
        lines.append(row("outputs/planNN/（%d 个计划目录）" % len(plan_olds), "outputs/验收证据/planNN/"))

    lines.append("\n## 三、outputs 散件搬移\n")
    lines.append("| 旧路径 | 新路径 |\n|---|---|\n")
    for old, new in moves:
        if old.startswith("outputs/") and (old.startswith("outputs/run_") or old.startswith("outputs/task_")):
            lines.append(row(old, new))

    lines.append("\n## 四、考卷副本（不改原评测资产）\n")
    lines.append("考卷从 `outputs/评测资产/` 与 `outputs/验收证据/` 复制到 `outputs/考卷/` 按能力分区的目录（长期情景记忆 / 工作记忆 / 短期对话记忆）；考卷内容逐字节不变，原文件保留在原位，详见 `outputs/考卷/README.md`。\n")

    lines.append("\n## 五、删除与留档\n")
    lines.append("- 删除的顶层 task 文件：%d 个（其中与证据指纹重复 %d 个）\n" % (
        len(clean["deletes_files"]), len(clean["dup_task_with_evidence"])))
    lines.append("- 删除的 run 目录：%d 个；保留 `%s`\n" % (len(clean["delete_runs"]), clean["kept_run"]))
    lines.append("- 保留的 task 样例：%d 个（完整 json/md/docx/pdf 组与最新单文件）\n" % len(clean["kept_task"]))
    lines.append("- 删除日志：%d 个（%s）\n" % (len(clean["delete_logs"]), ", ".join(clean["delete_logs"])))
    lines.append("- 移入归档的一次性工具：%d 个（reorg_*、build_career_report 及预览 pdf）\n" % len(clean["archive_moves"]))
    lines.append("- 未入库删除项压缩备份：`outputs/归档/未入库删除前备份_2026-12-26.tar.gz`；删除与留档明细：`outputs/归档/删除与留档清单.json`。\n")

    lines.append("\n## 六、全量映射明细\n")
    lines.append("完整机器可读映射：`outputs/归档/重构搬移映射.json`；重构前指纹：`outputs/归档/指纹清单_重构前.json`。\n")

    out = os.path.join(ROOT, "方案", "索引与归档", "目录迁移对照表.md")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(lines))
    print("written", out)


main()
