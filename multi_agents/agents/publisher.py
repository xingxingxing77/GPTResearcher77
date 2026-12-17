import logging

from .utils.file_formats import \
    write_md_to_pdf, \
    write_md_to_word, \
    write_text_to_md

from .utils.views import print_agent_output
from ..memory.task_memory import merge_task_memory_snapshots

logger = logging.getLogger(__name__)


class PublisherAgent:
    def __init__(self, output_dir: str, websocket=None, stream_output=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.output_dir = output_dir.strip()
        self.headers = headers or {}
        
    async def publish_research_report(self, research_state: dict, publish_formats: dict):
        layout = self.generate_layout(research_state)
        await self.write_report_by_formats(layout, publish_formats)

        return layout

    def generate_layout(self, research_state: dict):
        data = research_state.get("research_data") or {}
        sections = research_state.get("sections") or []
        # 按章节顺序渲染；标题不在 sections 里的旧草稿（重规划后的孤儿）排在最后
        ordered = [data[s] for s in sections if s in data]
        ordered += [v for k, v in data.items() if k not in sections]

        sections_text = '\n\n'.join(f"{item}" for item in ordered)
        references = '\n'.join(f"{reference}" for reference in research_state.get("sources", []))
        headers = research_state.get("headers", {})
        
        diagrams_text = ""
        diagrams = research_state.get("diagrams", [])
        if diagrams:
            diagrams_text = "\n## Visualizations\n" + "\n\n".join(diagrams) + "\n"

        layout = f"""# {headers.get('title')}
#### {headers.get("date")}: {research_state.get('date')}

## {headers.get("introduction")}
{research_state.get('introduction')}

## {headers.get("table_of_contents")}
{research_state.get('table_of_contents')}

{sections_text}

## {headers.get("conclusion")}
{research_state.get('conclusion')}
{diagrams_text}
## {headers.get("references")}
{references}
"""
        return layout

    async def write_report_by_formats(self, layout:str, publish_formats: dict):
        if publish_formats.get("pdf"):
            await write_md_to_pdf(layout, self.output_dir)
        if publish_formats.get("docx"):
            await write_md_to_word(layout, self.output_dir)
        if publish_formats.get("markdown"):
            await write_text_to_md(layout, self.output_dir)

    async def run(self, research_state: dict):
        task = research_state.get("task")
        publish_formats = task.get("publish_formats")
        if self.websocket and self.stream_output:
            await self.stream_output("logs", "publishing", f"正在基于已检索的数据发布最终研究报告……", self.websocket)
        else:
            print_agent_output(output="正在基于已检索的数据发布最终研究报告……", agent="PUBLISHER")
        final_research_report = await self.publish_research_report(research_state, publish_formats)
        update = {"report": final_research_report}
        snapshots = research_state.get("task_memory_snapshots") or []
        if snapshots:
            try:
                task = task if isinstance(task, dict) else {}
                update["task_memory"] = merge_task_memory_snapshots(
                    snapshots,
                    research_id=str(task.get("research_id") or ""),
                    session_id=str(task.get("session_id") or ""),
                    parent_research_id=str(task.get("parent_research_id") or ""),
                    query=str(task.get("query") or ""),
                    role="multi_agent",
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("汇总多智能体任务记忆快照失败：%s", exc)
        return update
