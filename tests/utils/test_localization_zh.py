"""全量中文化守卫测试。

只扫描源码字面量，不导入运行时依赖，避免默认测试环境缺包。
"""

import ast
import re
import warnings
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CJK = re.compile(r"[\u4e00-\u9fff]")
ASCII_WORD = re.compile(r"[A-Za-z]{3,}")

PROMPT_FILES = [
    "gpt_researcher/prompts.py",
    "multi_agents/agents/editor.py",
    "multi_agents/agents/reviewer.py",
    "multi_agents/agents/writer.py",
    "multi_agents/agents/fact_checker.py",
    "multi_agents/agents/reviser.py",
    "multi_agents/agents/visualizer.py",
    "multi_agents/legacy/ag2/agents/editor.py",
    "multi_agents/legacy/ag2/agents/orchestrator.py",
    "gpt_researcher/stages/image_generator.py",
    "gpt_researcher/stages/deep_research.py",
    "backend/chat/chat.py",
]

PROMPT_MARKERS = [
    "You are",
    "Your task",
    "Your goal",
    "Return ONLY",
    "You MUST",
    "Please provide",
    "Based on the above",
]

JSON_CONTRACT_FILES = [
    "gpt_researcher/prompts.py",
    "gpt_researcher/stages/deep_research.py",
    "multi_agents/agents/editor.py",
    "multi_agents/agents/writer.py",
]
JSON_KEYS = [
    "selected_tools",
    "relevance_score",
    "selection_reasoning",
    "suggestions",
    "section_number",
    "section_header",
    "image_prompt",
    "image_type",
    "title",
    "sections",
    "server",
    "agent_role_prompt",
    "table_of_contents",
    "introduction",
    "conclusion",
    "sources",
    "questions",
    "learnings",
    "insight",
    "sourceUrl",
    "followUpQuestions",
]

FORBIDDEN_UI_TEXT = [
    "Research History",
    "Agent Output",
    "Agent Work",
    "Human Feedback Required",
    "What would you like to research next",
    "Enter your topic, question",
    "MCP Servers Configuration",
    "Quick Presets",
    "No research history yet",
    "Start your first research journey",
    "Ask a question about this research report",
    "Connection Status",
    "Say Goodbye",
    "Start Researching",
    "Research Progress",
]

LOG_NAMES = {"info", "warning", "error", "debug", "exception", "critical", "print"}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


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


def _call_name(node):
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def test_prompt_files_have_no_english_prompt_markers():
    failures = []
    for relative in PROMPT_FILES:
        text = _read(relative)
        for marker in PROMPT_MARKERS:
            if marker in text:
                failures.append(f"{relative} 仍含英文提示词标记：{marker}")
    assert not failures, "\n".join(failures)


def test_json_contract_keys_preserved():
    combined = "\n".join(_read(relative) for relative in JSON_CONTRACT_FILES)
    missing = [
        key
        for key in JSON_KEYS
        if f'"{key}"' not in combined and f"'{key}'" not in combined and f"{key}:" not in combined
    ]
    assert not missing, f"JSON 契约字段丢失：{missing}"


def test_default_language_is_chinese():
    assert '"LANGUAGE": "chinese"' in _read("gpt_researcher/config/variables/default.py")


def test_project_logs_are_chinese():
    failures = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for root in ["gpt_researcher", "multi_agents", "backend"]:
            for path in (ROOT / root).rglob("*.py"):
                if "__pycache__" in path.parts:
                    continue
                try:
                    tree = ast.parse(path.read_text(encoding="utf-8"))
                except (SyntaxError, UnicodeDecodeError):
                    continue
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call) or _call_name(node) not in LOG_NAMES:
                        continue
                    if not node.args:
                        continue
                    text = _literal_text(node.args[0])
                    if text is None or not text.strip() or CJK.search(text):
                        continue
                    if len(ASCII_WORD.findall(text)) >= 2:
                        relative = path.relative_to(ROOT)
                        failures.append(f"{relative}:{node.lineno}: {text[:100]!r}")
    assert not failures, "\n".join(failures)


def test_static_ui_forbidden_english_text_absent():
    failures = []
    ui_files = list((ROOT / "frontend/nextjs").rglob("*.tsx")) + [
        ROOT / "frontend/index.html",
        ROOT / "frontend/scripts.js",
    ]
    for path in ui_files:
        if "node_modules" in path.parts or ".next" in path.parts or "dist" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for phrase in FORBIDDEN_UI_TEXT:
            if phrase in text:
                failures.append(f"{path.relative_to(ROOT)} 仍含英文 UI 文案：{phrase}")
    assert not failures, "\n".join(failures)
