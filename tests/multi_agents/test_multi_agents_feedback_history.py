"""人工反馈记忆：human 节点写历史、planner 拼进提示词、null 上限不报错。"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from multi_agents.agents.editor import EditorAgent
from multi_agents.agents.human import HumanAgent
from multi_agents.agents.plan_review import route_human_feedback


def test_no_feedback_appends_nothing():
    out = asyncio.run(
        HumanAgent().review_plan({"task": {"include_human_feedback": False}})
    )
    assert out["human_feedback"] is None
    assert out["human_feedback_history"] == []


def test_history_merged_into_planning_prompt():
    text = EditorAgent()._format_planning_instructions(
        "初始研究", True, ["第二章太浅", "补一个对比"], 3
    )
    assert "第二章太浅" in text and "补一个对比" in text
    assert "1." in text and "2." in text


def test_null_limit_never_raises():
    review = {"human_feedback": "再改", "plan_revision_count": 99}
    assert route_human_feedback(review, None) == "revise"


class _FakeSocket:
    """模拟 CustomLogsHandler：外层负责发，内层 websocket 负责收。"""

    class websocket:
        @staticmethod
        async def receive_text():
            return '{"type": "human_feedback", "content": "无"}'


async def _collect_prompt_and_review():
    sent = []

    async def stream_output(kind, content, output, websocket):
        sent.append(output)

    state = {
        "task": {"include_human_feedback": True},
        "sections": ["章节A", "章节B"],
    }
    out = await HumanAgent(_FakeSocket(), stream_output).review_plan(state)
    return sent[0], out


def test_prompt_lists_sections_as_chips():
    prompt, out = asyncio.run(_collect_prompt_and_review())
    assert "- 章节A" in prompt and "- 章节B" in prompt
    assert out["human_feedback"] is None  # “无”被归一为接受
    assert out["human_feedback_history"] == []


if __name__ == "__main__":
    test_no_feedback_appends_nothing()
    test_history_merged_into_planning_prompt()
    test_null_limit_never_raises()
    test_prompt_lists_sections_as_chips()
    print("OK: 反馈记忆与上限语义")
