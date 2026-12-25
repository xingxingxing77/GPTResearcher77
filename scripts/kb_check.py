#!/usr/bin/env python
"""知识库与任务栏结构自检（2026-12-25 起）。

检查：
1. 方案/Plan/ 下有 README 与六份主题文档 + 指标文档；
2. 方案/任务栏/ 只有 00-当前任务栏.md 一份 Markdown；
3. 旧分阶段计划目录已删除；
4. 知识库、任务栏、方案 README 里的相对 Markdown 链接存在；
5. 关键文档没有未收口的旧状态字样（待批准/执行中/未推送/草案待批准）。

退出码 0 全部通过；1 有失败项。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / "方案" / "Plan"
TASKBAR = ROOT / "方案" / "任务栏"

REQUIRED_PLAN_FILES = [
    "README.md",
    "01-规矩与禁做清单.md",
    "02-重大决策与架构演变.md",
    "03-失败回放与踩坑.md",
    "04-功能实现方式与先例.md",
    "05-当前架构与数据流.md",
    "06-记忆路线图与未立项.md",
    "07-指标文档.md",
]

OLD_PLAN_DIRS = [
    "01-中文化与上下文重构",
    "02-长期情景记忆与混合检索",
    "03-检索判定与评测体系",
    "04-判定层与多记忆产品化",
    "05-工作记忆评测与实现",
    "06-后续机制修复",
]

STALE_PATTERNS = ["待批准", "执行中", "未推送", "草案待批准", "🟡"]
# 维护规则本身描述“要清理这些字样”，跳过规则行。
STALE_SKIP_MARKERS = ("不留过期内容", "维护规则", "清理")

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def check_structure(errors: list[str]) -> None:
    for name in REQUIRED_PLAN_FILES:
        if not (PLAN / name).is_file():
            errors.append(f"缺少知识库文件: 方案/Plan/{name}")

    taskbars = sorted(p.name for p in TASKBAR.glob("*.md"))
    if taskbars != ["00-当前任务栏.md"]:
        errors.append(f"方案/任务栏/ 只应保留 00-当前任务栏.md，实际: {taskbars}")

    for dirname in OLD_PLAN_DIRS:
        if (PLAN / dirname).exists():
            errors.append(f"旧分阶段计划目录仍存在: 方案/Plan/{dirname}")

    plan_docs = sorted(p.name for p in PLAN.glob("*.md"))
    if len(plan_docs) != len(REQUIRED_PLAN_FILES):
        errors.append(
            f"方案/Plan/ 只应保留 {len(REQUIRED_PLAN_FILES)} 份文档，实际 {len(plan_docs)} 份: {plan_docs}"
        )


def check_links(errors: list[str]) -> None:
    targets = [
        PLAN / name for name in REQUIRED_PLAN_FILES
    ] + [TASKBAR / "00-当前任务栏.md", ROOT / "方案" / "README.md"]
    for path in targets:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for match in LINK_RE.finditer(text):
            link = match.group(1).strip()
            if link.startswith(("http://", "https://", "mailto:", "#")):
                continue
            link_path = link.split("#", 1)[0]
            if not link_path:
                continue
            resolved = (path.parent / link_path).resolve()
            if not resolved.exists():
                errors.append(f"链接失效: {path.relative_to(ROOT)} -> {link}")


def check_stale_phrases(errors: list[str]) -> None:
    for path in [TASKBAR / "00-当前任务栏.md"]:
        if not path.is_file():
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if any(marker in line for marker in STALE_SKIP_MARKERS):
                continue
            for pattern in STALE_PATTERNS:
                if pattern in line:
                    errors.append(
                        f"过期字样: {path.relative_to(ROOT)}:{lineno} 含“{pattern}”"
                    )


def main() -> int:
    errors: list[str] = []
    check_structure(errors)
    check_links(errors)
    check_stale_phrases(errors)
    if errors:
        print("KB_CHECK_FAILED")
        for item in errors:
            print(f"- {item}")
        return 1
    print("KB_CHECK_OK")
    print(f"plan_docs={len(REQUIRED_PLAN_FILES)} taskbar=00-当前任务栏.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
