"""流式展示文案的中文化守卫测试。

只检查项目代码里的固定字面量；查询、报告正文、JSON 负载等动态值会被跳过。
"""

import ast
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCAN_ROOTS = [ROOT / "gpt_researcher", ROOT / "multi_agents", ROOT / "backend"]
BACKEND_MESSAGE_FILES = [
    ROOT / "backend" / "server" / "server_utils.py",
    ROOT / "backend" / "server" / "websocket_manager.py",
    ROOT / "backend" / "server" / "app.py",
    ROOT / "backend" / "chat" / "chat.py",
]

CJK = re.compile(r"[\u4e00-\u9fff]")
ASCII_WORD = re.compile(r"[A-Za-z]{2,}")
ALLOWED_WORDS = {
    "ai",
    "api",
    "docx",
    "json",
    "llm",
    "markdown",
    "mcp",
    "pdf",
    "tavily",
    "token",
    "url",
    "urls",
    "websocket",
}
PROTOCOL_CONTENT = {
    "agent_generated",
    "chat",
    "error",
    "generated_images",
    "human_feedback",
    "inline_images",
    "logs",
    "mcp_init",
    "path",
    "planning_research",
    "question",
    "report",
    "research_report",
    "scraping_images",
    "selected_images",
    "starting_research",
    "subqueries",
    "unknown",
    "warning",
}


def _literal_text(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value
            for part in node.values
            if isinstance(part, ast.Constant) and isinstance(part.value, str)
        )
    return None


def _func_name(node):
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _iter_stream_output_messages():
    for root in SCAN_ROOTS:
        for path in root.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or _func_name(node) != "stream_output":
                    continue
                arg = node.args[2] if len(node.args) >= 3 else None
                if arg is None:
                    arg = next(
                        (keyword.value for keyword in node.keywords if keyword.arg == "output"),
                        None,
                    )
                if arg is None:
                    arg = next(
                        (keyword.value for keyword in node.keywords if keyword.arg == "content"),
                        None,
                    )
                if arg is None:
                    continue
                text = _literal_text(arg)
                if text is None or not text.strip():
                    continue
                yield path, node.lineno, text


def _iter_backend_messages():
    for path in BACKEND_MESSAGE_FILES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            for key, value in zip(node.keys, node.values):
                if not isinstance(key, ast.Constant) or key.value not in {
                    "content",
                    "detail",
                    "message",
                    "output",
                }:
                    continue
                text = _literal_text(value)
                if text is None or not text.strip():
                    continue
                if key.value == "content" and text in PROTOCOL_CONTENT:
                    continue
                yield path, node.lineno, key.value, text


def _english_words(text):
    return {word.lower() for word in ASCII_WORD.findall(text)} - ALLOWED_WORDS


def test_stream_output_fixed_messages_are_chinese():
    failures = []
    for path, line, text in _iter_stream_output_messages():
        relative = path.relative_to(ROOT)
        if not CJK.search(text):
            failures.append(f"{relative}:{line} 缺少中文：{text!r}")
            continue
        words = _english_words(text)
        if words:
            failures.append(f"{relative}:{line} 残留英文 {sorted(words)}：{text!r}")
    assert not failures, "\n".join(failures)


def test_backend_fixed_messages_are_chinese():
    failures = []
    for path, line, field, text in _iter_backend_messages():
        relative = path.relative_to(ROOT)
        if not CJK.search(text):
            failures.append(f"{relative}:{line} 字段 {field} 缺少中文：{text!r}")
            continue
        words = _english_words(text)
        if words:
            failures.append(f"{relative}:{line} 字段 {field} 残留英文 {sorted(words)}：{text!r}")
    assert not failures, "\n".join(failures)
