# 任务 2 测试替身挂接点调整

迁移后模型调用不再经过各模块的 `create_chat_completion`，原测试里打在该名字上的假函数拦不到新路径。按“只改替身挂接点、不改断言”的原则调整如下（断言与黄金文件不变）：

| 测试文件 | 原挂接点 | 新挂接点 |
|---|---|---|
| tests/context/test_golden_parity.py（curated） | `gpt_researcher.utils.llm.create_chat_completion` | `GenericLLMProvider.get_chat_response` + `from_provider`（提供商层，与对拍夹具一致） |
| tests/context/test_generate_report_rendering.py | `gpt_researcher.actions.report_generation.create_chat_completion` | `gpt_researcher.tools.model_gateway.get_llm`（假提供商；首次失败用例同时把 `model_gateway._sleep` 换为空操作） |
| tests/memory/test_working_memory_answer_coverage.py | `writer_mod.create_chat_completion` | `writer_mod.ModelGateway`（假网关，捕获 dict 含 messages 与全部调用参数） |
| tests/memory/test_working_memory_declaration_gate.py | `writer_mod.create_chat_completion` | `writer_mod.ModelGateway`（同上）；直接传入的 `llm_call` 替身签名加 `purpose` 参数 |
| tests/memory/test_working_memory_plan_coverage.py | `researcher_mod.create_chat_completion` | `researcher_mod.ModelGateway`（同步返回协程的假网关，配合 wait_for 替身捕获入参） |
| tests/memory/test_working_memory_weak_evidence.py | `researcher_module.create_chat_completion` | `researcher_module.ModelGateway`（`_FakeGateway` 适配旧假函数，异常转失败结局） |
| tests/test_quick_search.py、tests/test_quick_search_summary_context.py | `gpt_researcher.agent.create_chat_completion` | `gpt_researcher.tools.model_gateway.get_llm`（假提供商） |

产品代码里的调用点清点（任务 2 完成后）：`grep -rn "create_chat_completion(" gpt_researcher backend --include=*.py` 只剩工具调用专用入口 `utils/tools.py`、长期记忆 `memory/episodic.py`、`utils/llm.py` 封装定义、追问通道 `backend/chat/`、`backend/report_type/deep_research/example.py`、深度研究/图片/MCP（任务 3 待迁）。

任务 2 验证：定向/邻近 `tests/memory`（642）、`tests/context`（178，含对拍 11）、`tests/tools`、`tests/events` 全过；`tests/test_extract_json_with_regex.py`、`tests/test_pubmed_central_returns_list.py`、`tests/test_sub_query_normalization.py`、`tests/test_llm_max_tokens.py`、`tests/test_llm_usage_tracking.py`、`tests/test_nebius_provider.py` 22 条全过。
