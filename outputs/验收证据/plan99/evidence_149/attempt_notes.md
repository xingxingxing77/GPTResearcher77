# plan99 阶段二验收（evidence_149）：临时 LangGraph 配置/模型环境覆盖仓库 .env

{
  "old_dir": "outputs/plan99/evidence_148",
  "note": "旧目录 evidence_148 只读保留；后端路径通过结果沿用；LangGraph 路径失败原因依次为 metadata:null 422（147）、旧进程端口占用（148 attempt1）、LangGraph CLI 读取仓库 .env 把模型覆盖回本地 Ollama（148）。本轮 149 保留 metadata 修正并加临时 LangGraph config/env 文件覆盖 .env，不改仓库 .env。",
  "p143_d_sha": "1df7ba203592c5b1d1444d2f39b45548dbd32cbed55d3832c1f7d9200b651ee8",
  "backend_summary_sha": "9bc9995ed26d44a9acde3ad9795cc9d1434b5c3e0af36d4e0ea9a76474d532ce"
}

- 后端多智能体路径通过结果沿用 evidence_147；普通路径与阶段一沿用同代码同模型结果。
- 本轮只重跑 LangGraph 路径：在 work/langgraph_test_config.json 写临时配置，work/langgraph_env.env 写入验收模型环境（deepseek-v4.1-flash/OPENAI 兼容端点，文件不提交），并修正 stop_proc 在 Windows 下按进程树结束，避免残留端口。

- attempt1_graph_path/：临时配置在工作目录深层用相对路径 `..\\..\\..\\..`，LangGraph `_module_name_for_path` 不处理 Windows 反斜杠/多层 .. 导致相对导入失败；已改为在仓库根生成临时配置 .plan99_acceptance_langgraph.json（graph 用 `./multi_agents/agent.py:graph`，env 指向 work/langgraph_env.env，不提交配置/env；运行后清理）。

- attempt2_stream_parse/：LangGraph 图实际跑通（日志显示 writer/visualizer/publisher 完成），但验收脚本把 SSE 末尾状态事件（run_id/status）覆盖了 values 事件导致 report 记为 0；已改为只接受 `event: values` 的 data，并在缺失时补查 `/threads/{thread_id}/state`；未改产品代码。
