from .utils.views import emit_progress
from .utils.llms import call_model

class VisualizerAgent:
    def __init__(self, websocket=None, stream_output=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.headers = headers or {}

    async def generate_visualizations(self, research_state: dict):
        task = research_state.get("task")
        data = research_state.get("research_data", {})
        
        prompt = [
            {
                "role": "system",
                "content": "你是一名数据可视化智能体。你的任务是从提供的研究数据中提取关键数据点、流程或时间线，并生成一张相关的 Mermaid.js 图表（例如饼图、流程图或时间线），让报告更易读。",
            },
            {
                "role": "user",
                "content": f"研究数据：\n{data}\n\n请生成一个 Mermaid 图表块，展示这些数据中最有趣或最具结构性的方面。确保使用标准 markdown ```mermaid ... ``` 语法。如果完全没有适合生成图表的数据，请只返回字符串 'None'。"
            }
        ]

        outcome = await call_model(
            prompt, model=task.get("model"), purpose="ma.visualize"
        )
        return outcome.text if outcome.ok else None

    async def run(self, research_state: dict):
        emit_progress(
            "visualizing",
            "正在为研究报告生成可视化图表……",
            "VISUALIZER",
        )

        diagram_output = await self.generate_visualizations(research_state)
        if diagram_output is None:
            emit_progress("visualizing", "图表生成未完成", "VISUALIZER")
            return {"diagrams": []}

        diagrams = []
        if "None" not in diagram_output:
            diagrams.append(diagram_output)
            emit_progress("visualizing", "已生成图表。", "VISUALIZER")
        else:
            emit_progress(
                "visualizing", "没有适合生成可视化的数据。", "VISUALIZER"
            )

        return {"diagrams": diagrams}
