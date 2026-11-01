from .utils.views import print_agent_output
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

        response = await call_model(prompt, model=task.get("model"))
        return response

    async def run(self, research_state: dict):
        if self.websocket and self.stream_output:
            await self.stream_output(
                "logs",
                "visualizing",
                f"正在为研究报告生成可视化图表……",
                self.websocket,
            )
        else:
            print_agent_output(f"正在为研究报告生成可视化图表……", agent="VISUALIZER")

        diagram_output = await self.generate_visualizations(research_state)

        diagrams = []
        if "None" not in diagram_output:
            diagrams.append(diagram_output)
            if self.websocket and self.stream_output:
                await self.stream_output("logs", "visualizing", f"已生成图表。", self.websocket)
            else:
                print_agent_output(f"已生成图表。", agent="VISUALIZER")
        else:
            if self.websocket and self.stream_output:
                await self.stream_output("logs", "visualizing", "没有适合生成可视化的数据。", self.websocket)
            else:
                print_agent_output("没有适合生成可视化的数据。", agent="VISUALIZER")

        return {"diagrams": diagrams}
