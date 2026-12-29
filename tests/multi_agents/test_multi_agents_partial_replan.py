import asyncio
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from multi_agents.agents.editor import EditorAgent
from multi_agents.agents.publisher import PublisherAgent


def test_existing_sections_are_skipped():
    state = {
        "sections": ["A", "B"],
        "title": "T",
        "research_data": {"A": "draft-a", "B": "draft-b"},
        "task": {"query": "q"},
    }
    assert asyncio.run(EditorAgent().run_parallel_research(state)) == {"research_data": {}}


def test_publisher_orders_by_sections():
    layout = PublisherAgent("tmp").generate_layout({
        "sections": ["A", "B"],
        "research_data": {"B": "draft-b", "A": "draft-a"},
        "sources": [],
        "headers": {},
    })
    assert layout.index("draft-a") < layout.index("draft-b")


def test_prompt_keeps_unnamed_sections():
    text = EditorAgent()._format_planning_instructions("初研", True, ["第二章太浅"], 3)
    assert "原样保留" in text


if __name__ == "__main__":
    test_existing_sections_are_skipped()
    test_publisher_orders_by_sections()
    test_prompt_keeps_unnamed_sections()
    print("OK: 局部重规划")
