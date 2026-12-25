# plan99 阶段二验收（evidence_148）：修正 LangGraph assistants/search 请求体后重跑 LangGraph 路径

{
  "old_dir": "outputs/plan99/evidence_147",
  "p143_d_sha256": "7104d1a56b3d70398705abb97b8df3b7cf735f58d4ddef4b6de017efae1160ab",
  "backend_summary_sha256": "9bc9995ed26d44a9acde3ad9795cc9d1434b5c3e0af36d4e0ea9a76474d532ce",
  "langgraph_error_sha256": "76d53623ae123f991e6bb46edfc32478c1a78acd6b8db7ef97c6753e48025088",
  "note": "旧目录 evidence_147 只读保留；本轮仅在新目录 evidence_148 修正 LangGraph assistants/search 请求体（不再传 metadata:null）并重跑 LangGraph 路径；后端结果从 evidence_147 原样复制（同代码、同模型、同日期、同 stub 标记）。"
}

- 后端多智能体结果沿用 evidence_147（验收工装 stub_site 固定放行事实核查，同代码/模型/日期；stub_marker_backend.jsonl 记录注入进程）。
- 本轮仅重跑 `p143_d_e2e_langgraph.py`（LangGraph 本地服务路径）；修正两处 `/assistants/search` 请求体删除 `metadata: null`（langgraph-api 0.20.4 要求 metadata 为对象或省略），之后运行 verify 与 manifest。

- 第二次 LangGraph 运行（同目录 attempt1_stale_server/）因 2024 端口被前次失败遗留的 LangGraph 进程（PID 13676/27848）占用，脚本等到旧服务并收到 /assistants/search 500；已结束遗留进程并归档该次输出到 attempt1_stale_server/，未改脚本参数后重跑。
