# -*- coding: utf-8 -*-
"""Phase 6: write README.md files for outputs subdirectories."""
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
OUT = os.path.join(ROOT, "outputs")


def write(rel, text):
    p = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


TOP = """# outputs/ 总说明

本目录是 GPT Researcher 的验收证据、评测资产、考卷、备份与运行产物区。2026-12-26 目录重构后按主题归类：

| 目录 | 装什么 |
|---|---|
| `验收证据/` | 各计划（planNN）的验收证据目录 evidence_NNN，历史只读 |
| `考卷/` | 按考察能力分类的冻结考卷（长期情景记忆、工作记忆、短期对话记忆）与 README |
| `评测资产/` | 评测脚本与数据（长期情景记忆按版本、工作记忆按卷型） |
| `统一验证/` | 跨阶段统一验证（跨阶段验证）与同开检查（同开检查） |
| `验收交接/` | 验收报告、交接产物、前端截图 |
| `备份保活/` | Qdrant 云端备份（qdrant_backup）与保活日志 |
| `运行产物/` | 任务产物与单次运行的代表性样例 |
| `基准测试/` | 深度智能体基准语料与结果（原 deep_agents 的 benchmark 资产） |
| `归档/` | 指纹清单、迁移映射、删除清单、一次性历史工具与备份压缩包 |

迁移对照：`方案/索引与归档/目录迁移对照表.md`。
"""


def plan_readme(plan_dir, plan_name):
    base = os.path.join(OUT, "验收证据", plan_name)
    items = []
    for d in sorted(os.listdir(base)):
        full = os.path.join(base, d)
        if os.path.isdir(full):
            n = sum(len(fn) for _, _, fn in os.walk(full))
            items.append(f"- `{d}/`（{n} 个文件）")
        else:
            items.append(f"- `{d}`（文件）")
    text = f"# {plan_name} 验收证据索引\n\n" + "\n".join(items) + "\n"
    p = os.path.join(base, "README.md")
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def main():
    write("README.md", TOP)
    write("验收证据/README.md",
          "# 验收证据\n\n按计划编号 planNN 存放验收证据，每计划目录内为 evidence_NNN 或命名子目录（只读）。\n每计划一份 README 列出目录清单。\n")
    write("评测资产/README.md",
          "# 评测资产\n\n评测脚本与评测数据。\n\n- `长期情景记忆/v2`、`v3`、`v4`：原 memory_eval_v2/v3/v4（脚本、开发集、扩展批次等内部结构保留）\n- `工作记忆/标准卷`、`形状卷/v1..v5`、`部分覆盖卷/v1..v5r2`、`长任务卷`、`领域卷`、`拆分卷/v6`：原 wm_eval* 系列\n\n冻结考卷另存于 `../考卷/`（副本）；评测脚本内路径已同步到新目录。\n")
    write("统一验证/README.md",
          "# 统一验证\n\n- `跨阶段验证/`：原 unified_verification（evidence_168/171/173/183）\n- `同开检查/`：原 coexist_check（evidence_187）\n")
    write("验收交接/README.md",
          "# 验收交接\n\n- `上下文验收_2026-11-02/`：原 context_acceptance_2026-11-02\n- `记忆验收_2026-11-04/`：原 memory_acceptance_2026-11-04\n- `记忆交接_2026-11-07/`：原 memory_handoff_2026-11-07\n- `前端截图_2026-12-16/`：原 frontend_screens_2026-12-16\n")
    write("备份保活/README.md",
          "# 备份保活\n\n- `qdrant_backup/`：云端 Qdrant 全量备份（<时间戳>/ + manifest）与 `keepalive.log`\n\n脚本：`scripts/qdrant_backup.py backup|verify|restore`、`scripts/qdrant_keepalive.py`（默认路径已改到本目录）。\n")
    write("运行产物/README.md",
          "# 运行产物\n\n原顶层 597 个 task_* 文件与 10 个 run_* 目录按指纹比对后删除重复项，仅保留代表性样例：\n\n- `样例/任务产物样例/`：最新 3 个完整（json/md/docx/pdf）任务组 + 最新 2 个单 json 任务\n- `样例/单次运行样例/`：run_1797871593（AI 是否处于炒作周期？）\n\n被删除项的完整清单与压缩备份见 `../归档/`。\n")
    write("基准测试/README.md",
          "# 基准测试\n\n`深度智能体/benchmark_data` 与 `深度智能体/benchmark_results`：从 deep_agents/ 移入的基准语料与结果。\n")
    write("归档/README.md",
          "# 归档\n\n- `指纹清单_重构前.json`：重构前 outputs 全量 SHA-256 指纹清单\n- `重构搬移映射.json`：旧路径 → 新路径全量映射\n- `删除与留档清单.json`：删除与保留清单\n- `未入库删除前备份_2026-12-26.tar.gz`：删除项的压缩备份（回滚用）\n- `历史整理工具_2026-12-07/`：2026-12-07 方案文档整理的旧脚本与映射\n")

    base = os.path.join(OUT, "验收证据")
    for d in sorted(os.listdir(base)):
        if d.startswith("plan") and os.path.isdir(os.path.join(base, d)):
            plan_readme(None, d)
    print("readmes written")


main()
