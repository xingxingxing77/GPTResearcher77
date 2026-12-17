from multi_agents.agents import ChiefEditorAgent

chief_editor = ChiefEditorAgent({
  "query": "AI 是否处于炒作周期？",
  "max_sections": 3,
  "max_plan_revisions": 3,
  "follow_guidelines": False,
  "model": "deepseek-v4.1-flash",
  "guidelines": [
    "报告必须使用 APA 格式撰写",
    "每个子章节都必须使用超链接包含支撑来源。如果没有来源，请删除该子章节，或将其改写为上一节的一部分",
    "报告必须使用西班牙语撰写"
  ],
  "verbose": False
}, websocket=None, stream_output=None)
graph = chief_editor.init_research_team()
graph = graph.compile()
