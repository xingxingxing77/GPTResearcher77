#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""代码文件放置与命名自动检查（规则：方案/知识库/08-代码文件放置与命名规则.md）。

检查对象：git 已跟踪文件 + 未被忽略的新文件（本地忽略目录不查）。
“新文件” = 不在基线提交里的文件；基线默认取目录重构完成时的提交，
因此存量文件自动豁免，只有新建、重命名、拆分出来的路径受检。

检查项：
1. 仓库根目录只允许规则 §2.2 的文件与 §2.1 的目录；
2. 包根允许清单：gpt_researcher/、tests/、backend/、multi_agents/、frontend/；
3. 代码区新文件名必须是英文，且不是笼统名/版本后缀/备份词（§1.2、§1.3）；
4. tests/ 下新 .py 必须是 test_*.py / conftest.py / __init__.py（manual、fixtures、docs 除外）；
5. 新目录必须在知识库 05 或 08 里登记（§4 第 1 步）；
6. evals/、前端原型/、任意 legacy/ 下不得新增文件（§3、§5）。

用法：
  python scripts/check_file_placement.py                 # 检查并输出违规
  python scripts/check_file_placement.py --baseline <提交>  # 指定豁免基线
退出码：0 无违规；1 有违规或 git 调用失败。
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASELINE = "b885d9f"  # 目录归类重构完成的提交；之后的路径变化受检

# §2.2 仓库根目录允许的文件
ROOT_FILES = {
    "main.py", "cli.py",
    "pyproject.toml", "setup.py", "requirements.txt", "requirements-ci.txt", "poetry.toml",
    "Dockerfile", "Dockerfile.fullstack", "docker-compose.yml", "Procfile", "langgraph.json",
    "README.md", "README-ja_JP.md", "README-ko_KR.md", "README-zh_CN.md",
    "AGENTS.md", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md", "ISSUE_BACKLOG.md",
    "LICENSE", "citation.cff",
    ".env.example", ".mcp.json", ".python-version", ".gitignore", ".dockerignore",
    ".gitleaks.toml", ".cursorignore", ".cursorrules", "CURSOR_RULES.md",
}
# §2.1 顶层目录（规则里列出的 + 本地工具目录）
ROOT_DIRS = {
    "gpt_researcher", "backend", "multi_agents", "frontend", "tests", "scripts", "tools", "docs",
    "deep_agents", "reranker", "evals", "mcp-server", "skills", "terraform", ".github",
    "outputs", "方案", "前端原型", "data", "logs",
}
LOCAL_DIRS = {".git", ".venv", ".idea", ".vscode", ".zcode", ".codebuddy", ".openidea",
              ".claude", ".codex-plugin", ".codex-orca-wrappers", ".agent-handoff",
              ".pytest_cache", ".mypy_cache", "__pycache__", ".tmp", ".worktrees", ".screenshots"}

# 各包根允许的文件（§2.3–§2.6）
PACKAGE_ROOT_FILES = {
    "gpt_researcher": {"__init__.py", "agent.py", "prompts.py"},
    "tests": {"__init__.py"},
    "backend": {"__init__.py", "run_server.py", "utils.py", "requirements.txt", "runtime.txt",
                "Dockerfile", "Procfile"},
    "multi_agents": {"__init__.py", "agent.py", "main.py", "README.md", "langgraph.json",
                     "task.json", "package.json", "requirements.txt"},
    "frontend": {"README.md", "index.html", "scripts.js", "styles.css", "pdf_styles.css"},
}
# 包根下允许的子目录（新子目录另由第 5 项“须登记”把关）
PACKAGE_ROOT_DIRS = {
    "gpt_researcher": set(),  # 一级子包属重大变更，必须登记后才合法
    "tests": set(),
    "backend": {"chat", "legacy", "report_type", "server", "styles"},
    "multi_agents": {"agents", "legacy", "memory"},
    "frontend": {"nextjs", "static", "design-prototypes"},
}

CODE_AREAS = ("gpt_researcher/", "backend/", "multi_agents/", "frontend/", "tests/", "scripts/",
              "tools/", "deep_agents/", "reranker/")
# 只读、不得新增的目录
READONLY_PREFIXES = ("evals/", "前端原型/")
READONLY_PARTS = ("legacy",)

BANNED_STEMS = {"utils", "helpers", "misc", "common", "tmp", "new", "final"}
BANNED_STEM_PATTERNS = [
    re.compile(r"(^|_)v\d+$"),            # xxx_v2
    re.compile(r"(^|_)\d+$"),             # test2
    re.compile(r"(^|_)(old|copy|bak|backup)$"),
]
# tests/ 下允许非 test_ 前缀 .py 的目录
TESTS_FREE_DIRS = {"tests/manual", "tests/fixtures", "tests/docs"}


def git_z(args: list[str]) -> list[str]:
    r = subprocess.run(["git", "-C", str(ROOT)] + args, capture_output=True)
    if r.returncode != 0:
        print("GIT_FAIL", args, r.stderr.decode("utf-8", "replace")[:300])
        sys.exit(1)
    return [x.decode("utf-8") for x in r.stdout.split(b"\0") if x]


def current_files() -> list[str]:
    return sorted(set(git_z(["ls-files", "-z"])) | set(git_z(["ls-files", "-z", "--others", "--exclude-standard"])))


def registered_text() -> str:
    kb = ROOT / "方案" / "知识库"
    return ((kb / "05-当前架构与数据流.md").read_text(encoding="utf-8")
            + (kb / "08-代码文件放置与命名规则.md").read_text(encoding="utf-8"))


def is_code_area(path: str) -> bool:
    return path.startswith(CODE_AREAS)


def check_name(path: str) -> list[str]:
    p = Path(path)
    stem, suffix = p.stem, p.suffix
    errs = []
    if suffix in {".py", ".ts", ".tsx", ".js", ".jsx", ".bat", ".sh", ".toml", ".yml", ".yaml", ".json"} \
            and not p.name.isascii():
        errs.append(f"代码区文件名必须是英文：{path}")
    if stem.lower() in BANNED_STEMS:
        errs.append(f"笼统名（规则 §1.3）：{path}")
    for pat in BANNED_STEM_PATTERNS:
        if pat.search(stem.lower()):
            errs.append(f"版本后缀/备份词命名（规则 §1.2）：{path}")
            break
    return errs


def main() -> int:
    argv = sys.argv[1:]
    baseline = DEFAULT_BASELINE
    if "--baseline" in argv:
        baseline = argv[argv.index("--baseline") + 1]
    base = set(git_z(["ls-tree", "-r", "--name-only", "-z", baseline]))
    base_dirs: set[str] = set()
    for f in base:
        parts0 = f.split("/")
        for i in range(1, len(parts0)):
            base_dirs.add("/".join(parts0[:i]))
    files = current_files()
    docs = registered_text()

    errors: list[str] = []
    new_dirs_seen: set[str] = set()
    for path in files:
        parts = path.split("/")
        # ---- 1. 仓库根
        if len(parts) == 1 and path not in ROOT_FILES:
            errors.append(f"仓库根目录不允许的文件（规则 §2.2）：{path}")
        if len(parts) > 1 and parts[0] not in ROOT_DIRS and parts[0] not in LOCAL_DIRS:
            errors.append(f"未登记的顶层目录（规则 §2.1，新增须用户批准）：{parts[0]}/")
        # ---- 2. 包根允许清单
        if len(parts) == 2 and parts[0] in PACKAGE_ROOT_FILES:
            allowed_files = PACKAGE_ROOT_FILES[parts[0]]
            allowed_dirs = PACKAGE_ROOT_DIRS[parts[0]]
            if parts[1] not in allowed_files and parts[1] not in allowed_dirs:
                if not (parts[0] == "scripts" and parts[1].endswith(".py")):
                    errors.append(f"包根不允许的文件（规则 §2）：{path}")
        # ---- 3/4. 只针对新文件
        if path in base:
            continue
        if parts[0] == "scripts" and len(parts) == 2 and parts[1].endswith(".py"):
            continue  # 运维脚本允许放 scripts/ 根
        if is_code_area(path) and not path.startswith(READONLY_PREFIXES):
            errors.extend(check_name(path))
        if path.startswith("tests/") and path.endswith(".py") and len(parts) > 2:
            d = "/".join(parts[:-1])
            name = parts[-1]
            if d not in TESTS_FREE_DIRS and not (name.startswith("test_") or name in {"conftest.py", "__init__.py"}):
                errors.append(f"tests/ 下新 .py 必须是 test_*.py / conftest.py / __init__.py：{path}")
        # ---- 6. 只读目录
        if path.startswith(READONLY_PREFIXES):
            errors.append(f"只读目录不得新增文件（规则 §5）：{path}")
        if any(part == "legacy" for part in parts[:-1]):
            errors.append(f"legacy/ 内不得新增文件（规则 §3）：{path}")
        if parts[0] == "outputs" and len(parts) == 2:
            errors.append(f"outputs/ 根目录不得新增散件（规则 §2.10）：{path}")

    # ---- 5. 新目录须登记
    for path in files:
        parts = path.split("/")
        for i in range(1, len(parts)):
            d = "/".join(parts[:i])
            if d in base_dirs or d in new_dirs_seen or parts[0] in LOCAL_DIRS:
                continue
            new_dirs_seen.add(d)
            if parts[0] == "outputs":
                continue  # outputs 按中文主题结构由 08 §2.10 管，散件已在上面查
            if d not in docs:
                errors.append(f"新目录未在知识库 05/08 登记（规则 §4 第 1 步）：{d}/")

    if errors:
        print("FILE_PLACEMENT_CHECK_FAILED")
        for e in errors:
            print(" -", e)
        print(f"共 {len(errors)} 项违规")
        return 1
    print("FILE_PLACEMENT_CHECK_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
