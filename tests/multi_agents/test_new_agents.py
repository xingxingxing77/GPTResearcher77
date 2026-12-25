import sys
import os
import asyncio

import pytest
from dotenv import load_dotenv

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from multi_agents.agents.fact_checker import FactCheckerAgent
from multi_agents.agents.visualizer import VisualizerAgent
import multi_agents.agents.fact_checker
import multi_agents.agents.visualizer

# Mock call_model（return ModelOutcome after plan 118）
from gpt_researcher.tools.model_gateway import ModelOutcome


async def mock_call_model(prompt, model=None, response_format=None, *, purpose=None, **kwargs):
    prompt_text = str(prompt)
    if "事实核查" in prompt_text:
        return ModelOutcome(ok=True, text="- Inaccuracy: You claim it will replace all jobs by 2025, but the research data says it will create new jobs.")
    elif "数据可视化" in prompt_text:
        return ModelOutcome(ok=True, text="```mermaid\npie title AI Jobs Impact\n    \"New Jobs Created\": 80\n    \"Jobs Replaced\": 20\n```")
    return ModelOutcome(ok=True, text="None")


@pytest.mark.asyncio
async def test_agents(monkeypatch):
    monkeypatch.setattr(multi_agents.agents.fact_checker, "call_model", mock_call_model)
    monkeypatch.setattr(multi_agents.agents.visualizer, "call_model", mock_call_model)
    # Mock 研究状态
    state = {
        "task": {
            "model": "gpt-4o"
        },
        "introduction": "AI is definitely in a hype cycle and many claim it will replace all jobs by 2025.",
        "conclusion": "In conclusion, AI is completely overhyped and has no real utility.",
        "research_data": [
            {"title": "AI Trends 2024", "content": "AI adoption has increased by 50% year-over-year. 80% of companies report using AI for specific utility tasks like data processing. Predictions indicate it will create new jobs, not replace all of them by 2025."}
        ]
    }
    
    print("--- Testing FactCheckerAgent ---")
    fact_checker = FactCheckerAgent()
    try:
        fc_result = await fact_checker.run(state)
        print("FactChecker Result:")
        print(fc_result)
    except Exception as e:
        print(f"FactChecker Failed: {e}")
    
    print("\n--- Testing VisualizerAgent ---")
    visualizer = VisualizerAgent()
    try:
        vis_result = await visualizer.run(state)
        print("Visualizer Result:")
        print(vis_result)
    except Exception as e:
        print(f"Visualizer Failed: {e}")

if __name__ == "__main__":
    asyncio.run(test_agents())
