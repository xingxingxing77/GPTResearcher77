"""report_type 单一来源：multi_agents 必须来自枚举，后端分派不再写裸字符串。"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gpt_researcher.utils.enum import ReportType


def test_multi_agents_in_enum():
    assert "multi_agents" in {t.value for t in ReportType}


def test_backend_has_no_literal_multi_agents_comparison():
    for name in ("backend/server/app.py", "backend/server/websocket_manager.py"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert '"multi_agents"' not in text, f"{name} 仍在用裸字符串比较 report_type"


if __name__ == "__main__":
    test_multi_agents_in_enum()
    test_backend_has_no_literal_multi_agents_comparison()
    print("OK: report_type 单一来源")
