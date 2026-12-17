from dotenv import load_dotenv
import sys
import os
import uuid
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from multi_agents.agents import ChiefEditorAgent
import asyncio
import json
from gpt_researcher.utils.enum import Tone

# 若设置了 API key，则使用 LangSmith 运行
if os.environ.get("LANGCHAIN_API_KEY"):
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
load_dotenv()

def open_task():
    # 获取当前脚本所在目录
    current_dir = os.path.dirname(os.path.abspath(__file__))
    # 构造 task.json 的绝对路径；测试可用环境变量指向临时任务配置
    task_json_path = os.environ.get("MULTI_AGENTS_TASK_PATH") or os.path.join(current_dir, 'task.json')
    
    with open(task_json_path, 'r') as f:
        task = json.load(f)

    if not task:
        raise Exception("未找到任务。请确认 multi_agents 目录中存在有效的 task.json，并包含必要的任务信息。")

    # 若环境变量中定义了 STRATEGIC_LLM，则用其覆盖模型
    strategic_llm = os.environ.get("STRATEGIC_LLM")
    if strategic_llm and ":" in strategic_llm:
        # 提取模型名（第一个冒号之后的部分）
        model_name = strategic_llm.split(":", 1)[1]
        task["model"] = model_name
    elif strategic_llm:
        task["model"] = strategic_llm

    return task


# 将一个查询字符串装进task模板中，交给多智能体总编跑完，把最终报告传出去
async def run_research_task(query, websocket=None, stream_output=None, tone=Tone.Objective, headers=None,
                            session_reuse=None, session_id=None, parent_research_id=None, research_id=None):
    task = open_task()
    task["query"] = query
    if research_id:
        task["research_id"] = str(research_id)
    if session_id:
        task["session_id"] = str(session_id)
    if parent_research_id:
        task["parent_research_id"] = str(parent_research_id)
    if isinstance(session_reuse, dict):
        task["session_reuse"] = session_reuse

    chief_editor = ChiefEditorAgent(task, websocket, stream_output, tone, headers)
    research_report = await chief_editor.run_research_task()

    if websocket and stream_output:
        await stream_output("logs", "research_report", research_report, websocket)

    return research_report

async def main():
    task = open_task()

    chief_editor = ChiefEditorAgent(task)
    research_report = await chief_editor.run_research_task(task_id=uuid.uuid4())

    return research_report

if __name__ == "__main__":
    asyncio.run(main())
