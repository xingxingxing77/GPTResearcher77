# 计划 108 完整测试与环境说明（任务 7）

- 命令（冻结提交 `7649289`）：`NO_PROXY=localhost,127.0.0.1,::1 FAST_LLM=openai:gpt-5.4-mini SMART_LLM=openai:gpt-5.4 STRATEGIC_LLM=openai:gpt-5.4 .venv/Scripts/python.exe -m pytest tests -q`
- 结果：1070 passed，8 failed，1 skipped（日志 `pytest_full.log`）。
- 说明：加 FAST/SMART/STRATEGIC_LLM 覆盖是为了避免测试收集阶段导入的历史脚本 `load_dotenv()` 把 `.env` 的本地 ollama 模型注入配置，而 Ollama 空闲已退出时会让金标准对拍里的真实模型调用按旧重试规则空等（每次约 60 秒）；覆盖后配置与仓库默认 `openai:gpt-5.4-mini / gpt-5.4` 相同，且无 key 时快速失败。此覆盖与计划 108 产品代码无关。
- 8 条失败逐条分类：
  1. `tests/backend/test_write_md_to_pdf_filename.py::test_empty_filename_does_not_write_dot_pdf` — 本机缺 WeasyPrint 原生库 `libgobject-2.0-0`（计划 106/107 已知环境失败）。
  2. `tests/test_serper_returns_list.py` 3 条 — requests stub 环境问题（计划 106/107 已知环境失败）。
  3. `tests/test_mcp.py::test_web_search_mcp`、`test_github_mcp` 2 条 — `async def` 未经 pytest-asyncio 标记，报 "async def functions are not natively supported"；该文件与 pytest 配置本次均未改动，属既有测试工装问题。
  4. `tests/test_logging_output.py::test_log_output_file`、`tests/test_researcher_logging.py::test_researcher_logging` 2 条 — 依赖真实 Tavily 检索与日志落盘。用 opencode 模型环境复跑（`pytest_logging_opencode.log`）：模型调用成功，但 Tavily 返回 401 Unauthorized、无 JSON 日志文件，断言失败；属外部密钥/环境问题。这两条不在计划 108 改动的调用链判定范围内（迁移后的 `generate_sub_queries` 正常发起了模型调用并回退）。
- 与计划 107 全量基线（1039 passed / 4 failed / 1 skipped）相比：**没有发现与计划 108 改动相关的失败**；增量测试为任务 1 网关 9 条、任务 5 额度 6 条、任务 6 空报告 3 条、任务 7 用途标签 12 条等，总通过数增加。
- 定向与邻近测试：
  - `tests/memory`：642 passed（`pytest_memory.log`）。
  - `tests/context` + `tests/tools` + `tests/events` + `tests/stages`：199 passed（`pytest_neighbor.log`；含对拍 11 条全过）。
  - `tests/tools/test_output_quota.py`：6 passed（先实施前 6 failed）。
  - `tests/test_report_generation_failure_notice.py`：3 passed。
  - `tests/tools/test_purpose_labels.py`：12 passed。
