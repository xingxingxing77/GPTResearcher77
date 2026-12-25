"""多智能体接线冒烟：主图与章节子图都必须能建起来，不调用任何 LLM。"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from multi_agents.agents import ChiefEditorAgent, EditorAgent


def test_workflows_build():
    # 建图时会按 query 建输出目录，切到临时目录避免污染仓库
    os.chdir(tempfile.mkdtemp())

    ChiefEditorAgent({"query": "smoke"}).init_research_team().compile()
    EditorAgent()._create_workflow().compile()


if __name__ == "__main__":
    test_workflows_build()
    print("OK: 主图与章节子图均可构建")
