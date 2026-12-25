# 计划 108 调用点迁移对照表

记录每个调用点迁移前后的参数（模型、提供商、额度、温度、是否流式、成本回调）与用途标签。
“临时网关”表示所在函数拿不到 `researcher.gateway`，按 cfg 临时建网关（events=None，按当前任务总线发事件），成本回调显式传入，保持与原调用一致。

## 任务 2：主线研究的调用点

| 文件 | 函数 | 档位 | 用途标签 | 迁移前 | 迁移后 | 备注 |
|---|---|---|---|---|---|---|
| gpt_researcher/actions/agent_creator.py | choose_agent() | smart | agent.select_role | model=cfg.smart_llm_model, temperature=0.15, llm_provider=cfg.smart_llm_provider, llm_kwargs=cfg.llm_kwargs, cost_callback=cost_callback, 额度未传（默认 4000） | ModelTier.SMART, purpose=agent.select_role, model/temperature/provider/llm_kwargs 原样, max_tokens=4000（任务 5 再补齐）, cost_callback=cost_callback，临时网关 | 失败（outcome.ok=False）走原 except 分支 response=None → handle_json_error(None) |
| gpt_researcher/actions/query_processing.py | generate_sub_queries() 第 1 级 | strategic | plan.sub_queries（attempt=1） | model=cfg.strategic_llm_model, llm_provider=cfg.strategic_llm_provider, max_tokens=None, llm_kwargs=cfg.llm_kwargs, reasoning_effort=medium, cost_callback=cost_callback | 同左原样, purpose=plan.sub_queries, attempt=1, 临时网关 | 控制流三级降级不改；第一级仍显式 max_tokens=None |
| 同上 | generate_sub_queries() 第 2 级 | strategic | plan.sub_queries（attempt=2） | model=cfg.strategic_llm_model, max_tokens=cfg.strategic_token_limit, llm_provider=cfg.strategic_llm_provider, llm_kwargs=cfg.llm_kwargs, cost_callback=cost_callback | 同左原样, purpose=plan.sub_queries, attempt=2, 临时网关 | 温度/推理强度用旧默认（0.4 / medium） |
| 同上 | generate_sub_queries() 第 3 级 | smart | plan.sub_queries（attempt=3） | model=cfg.smart_llm_model, temperature=cfg.temperature, max_tokens=cfg.smart_token_limit, llm_provider=cfg.smart_llm_provider, llm_kwargs=cfg.llm_kwargs, cost_callback=cost_callback | 同左原样, purpose=plan.sub_queries, attempt=3, 临时网关 | 第 3 级仍失败时抛 RuntimeError（与旧异常路径一致） |
| gpt_researcher/actions/report_generation.py | write_report_introduction() | smart | report.introduction | model=config.smart_llm_model, temperature=0.25, llm_provider=config.smart_llm_provider, stream=True, websocket=websocket, max_tokens=config.smart_token_limit, llm_kwargs=config.llm_kwargs, cost_callback=cost_callback | 同左原样, purpose=report.introduction, 临时网关 | 失败仍返回 "" |
| 同上 | write_conclusion() | smart | report.conclusion | 同引言参数（temperature=0.25, stream=True, max_tokens=config.smart_token_limit） | 同左原样, purpose=report.conclusion, 临时网关 | 失败仍返回 "" |
| 同上 | summarize_url() | smart | report.summarize_url | model=config.smart_llm_model, temperature=0.25, llm_provider=config.smart_llm_provider, stream=True, websocket=websocket, max_tokens=config.smart_token_limit, llm_kwargs, cost_callback | 同左原样, purpose=report.summarize_url, 临时网关 | 失败仍返回 "" |
| 同上 | generate_draft_section_titles() | smart | report.section_titles | model=config.smart_llm_model, temperature=0.25, llm_provider=config.smart_llm_provider, stream=True, websocket=None, max_tokens=config.smart_token_limit, llm_kwargs, cost_callback | 同左原样, purpose=report.section_titles, 临时网关 | 失败仍返回 [] |
| 同上 | generate_report() 第 1 次 | smart | report.write | model=cfg.smart_llm_model, temperature=0.35, llm_provider=cfg.smart_llm_provider, stream=True, websocket=websocket, max_tokens=cfg.smart_token_limit, llm_kwargs, cost_callback | 同左原样, purpose=report.write, 临时网关 | 失败走第 2 次（单条用户消息）原样保留；任务 6 再改空报告文案 |
| 同上 | generate_report() 第 2 次 | smart | report.write | model=cfg.smart_llm_model, temperature=0.35, llm_provider=cfg.smart_llm_provider, stream=True, websocket=websocket, max_tokens=cfg.smart_token_limit, llm_kwargs, cost_callback | 同左原样, purpose=report.write, 临时网关 | 第 2 次仍失败只记日志、返回原值（任务 6 统一改） |
| gpt_researcher/stages/researcher.py | _check_plan_coverage() | fast | plan.coverage | model=cfg.fast_llm_model, llm_provider=cfg.fast_llm_provider, temperature=0.2, max_tokens=_PLAN_COVERAGE_MAX_TOKENS=65536, llm_kwargs=cfg.llm_kwargs, cost_callback=self.researcher.add_costs；外层 asyncio.wait_for(timeout=120) | 同左原样, purpose=plan.coverage；优先 researcher.gateway；无 gateway 时临时网关显式传 add_costs | 外层超时值与超时分支不改 |
| 同上 | _apply_bounded_llm_rewrite() | fast | recovery.llm_rewrite | model=model or None, llm_provider=provider or None, temperature=0.2, max_tokens=fast_token_limit（缺省 LLM_REWRITE_MAX_TOKENS）, llm_kwargs=cfg.llm_kwargs, cost_callback=job["cost_callback"]；外层 asyncio.wait_for(timeout=LLM_REWRITE_TIMEOUT_S) | 同左原样, purpose=recovery.llm_rewrite；临时网关（不带绑定回调）显式传 job["cost_callback"] | 超时/失败状态（llm_timeout/llm_error）与控制流不变 |
| gpt_researcher/stages/writer.py | _declaration_llm_call() 闭包 | fast | 由调用方传入：report.declaration_gate | model=cfg.fast_llm_model, llm_provider=cfg.fast_llm_provider, temperature=0.2, max_tokens=_ANSWER_COVERAGE_MAX_TOKENS=65536, llm_kwargs, cost_callback=self.researcher.add_costs | 闭包改为 call(prompt, purpose)；purpose 传给网关；优先 researcher.gateway；无 gateway 时临时网关显式传 add_costs | confirm_declaration_items 传 report.declaration_gate |
| 同上 | _check_answer_coverage_impl() 内 llm_call 闭包 | fast | report.answer_coverage / report.answer_slots_retry / report.report_absences | 同上闭包参数 | 同左原样；check_answer_coverage_llm 三个调用点分别传主核对、重试、资料缺口抽取标签 | 闭包签名 call(prompt, purpose) |
| gpt_researcher/agent.py | quick_search() | smart | search.quick_summary | model=self.cfg.smart_llm_model, llm_provider=self.cfg.smart_llm_provider, max_tokens=self.cfg.smart_token_limit, llm_kwargs=self.cfg.llm_kwargs, cost_callback=self.add_costs | ModelGateway 即 self.gateway（绑定 add_costs），参数原样, purpose=search.quick_summary | 失败时抛 RuntimeError（与原异常路径一致） |
| gpt_researcher/context/research_context.py | _llm_call() | smart（按传入模型，trust 用 smart） | context.trust_curate | 把 TrustSelector 传来的 kwargs 原样交给 create_chat_completion（默认 temperature=0.4、max_tokens=4000） | 按原参数逐个传给 ModelGateway.text（smart, purpose=context.trust_curate），临时网关 events=None、cost_callback=None，成本回调按传入值 | 失败时抛 RuntimeError（原异常路径）；trust 仍 fail-open |

## 任务 3：其余调用点

| 文件 | 函数 | 档位 | 用途标签 | 迁移前 | 迁移后 | 备注 |
|---|---|---|---|---|---|---|
| gpt_researcher/stages/deep_research.py | generate_search_queries() | strategic | deep_research.queries | model=cfg.strategic_llm_model, llm_provider=cfg.strategic_llm_provider, reasoning_effort=cfg.reasoning_effort, temperature=0.4, 额度未传（默认 4000）, 无成本回调 | 同左原样（显式 max_tokens=4000 保留原默认）, 临时网关（无成本回调）, purpose=deep_research.queries | 失败时抛 RuntimeError（与原异常路径一致） |
| 同上 | generate_research_plan() | strategic | deep_research.plan | model=cfg.strategic_llm_model, llm_provider=cfg.strategic_llm_provider, reasoning_effort=High, temperature=0.4, 额度未传（默认 4000）, 无成本回调 | 同左原样（显式 max_tokens=4000）, 临时网关, purpose=deep_research.plan | 同上 |
| 同上 | process_research_results() | strategic | deep_research.results | model=cfg.strategic_llm_model, llm_provider=cfg.strategic_llm_provider, temperature=0.4, reasoning_effort=High, max_tokens=4000（写死）, 无成本回调 | 同左原样（任务 5 再改为档位配置值）, 临时网关, purpose=deep_research.results | 同上 |
| gpt_researcher/stages/image_generator.py | 规划图片概念（plan_and_generate_images 前一步） | fast | images.plan | model=cfg.fast_llm_model, temperature=0.4, llm_provider=cfg.fast_llm_provider, max_tokens=4000（写死）, llm_kwargs=cfg.llm_kwargs, cost_callback=self.researcher.add_costs | 同左原样（任务 5 再把 max_tokens 改为档位配置值）, 临时网关并显式传 add_costs, purpose=images.plan | 失败仍记日志返回 [] |
| 同上 | analyze_report_for_images() | fast | images.generate | model=cfg.fast_llm_model, temperature=0.3, llm_provider=cfg.fast_llm_provider, stream=False, websocket=None, max_tokens=4000（写死）, llm_kwargs=cfg.llm_kwargs, 无成本回调 | 同左原样（任务 5 再改 max_tokens）, 临时网关（无成本回调）, purpose=images.generate | 失败仍记日志返回 [] |
| gpt_researcher/mcp/tool_selector.py | _call_llm_for_tool_selection() | strategic | mcp.tool_selection | model=cfg.strategic_llm_model, temperature=0.0, llm_provider=cfg.strategic_llm_provider, llm_kwargs=cfg.llm_kwargs, 额度未传（默认 4000）, cost_callback=researcher.add_costs（有则传） | 同左原样（显式 max_tokens=4000，任务 5 再改）, 临时网关显式传成本回调, purpose=mcp.tool_selection | 失败仍记日志返回 "" |
| backend/report_type/deep_research/example.py | generate_feedback() | smart | example.deep_research.feedback | llm_provider="openai", model="o3-mini", temperature=0.7, max_tokens=500, reasoning_effort=High, 无成本回调 | 同左原样（cfg=None 的临时网关）, purpose=example.deep_research.feedback | 示例脚本；失败抛 RuntimeError |
| 同上 | generate_serp_queries() | smart | example.deep_research.queries | llm_provider="openai", model="gpt-4o", temperature=0.7, max_tokens=1000 | 同左原样, purpose=example.deep_research.queries | 同上 |
| 同上 | process_serp_result() | smart | example.deep_research.results | llm_provider="openai", model="o3-mini", temperature=0.7, max_tokens=1000, reasoning_effort=High | 同左原样, purpose=example.deep_research.results | 同上 |
| gpt_researcher/utils/llm.py | construct_subtopics() | smart | report.subtopics | 经 LangChain `get_llm` 链（prompt→provider.llm→PydanticOutputParser），reasoning 模型用 reasoning_effort=High，其他用 config.temperature，max_tokens=config.smart_token_limit，无成本回调 | `gateway.json(ModelTier.SMART, [{"role":"user","content": prompt.format(...)}], purpose=report.subtopics, schema=Subtopics, temperature=getattr(config,"temperature",None))`，临时网关（无成本回调） | 解析失败/校验失败/异常仍原样返回传入的 subtopics；模型按档位配置取 smart_llm_model / smart_llm_provider |

任务 3 测试替身调整：`tests/test_deep_research_parsing.py` 的 6 处 `deep_research_module.create_chat_completion` 改为 `deep_research_module.ModelGateway` 假网关（`_FakeGateway`，保留入参、返回 `ModelOutcome`），断言不变。任务 3 验证：`tests/test_deep_research_parsing.py`、`tests/test_construct_subtopics_error_log.py`、`tests/test_mcp_client_config.py`、`tests/stages`、`tests/test_localization_zh.py`、对拍 11 条与 `tests/memory` 642 条全过。

## 任务 6：空报告改为明确说明

- `report_generation.py`：新增模块级常量 `_RETURN_GENERATION_FAILURE_NOTICE=True`（回滚开关）、固定文案 `_generation_failure_notice(query, source_count)`、判定 `_is_generation_failure_notice(text)`；`generate_report()` 第二次也失败时不再留空，返回固定说明并发 `EventKind.WARNING` 事件 `report_generation_failed`（步骤名同）；返回前对固定说明跳过 `append_numbered_references`。
- `stages/writer.py`：`write_report()` 识别固定说明后不追加“未覆盖”声明；`_check_answer_coverage_impl()` 的跳过条件加上 `_is_generation_failure_notice(body)`（记 `skipped`，不调模型）。
- 测试：`tests/test_report_generation_failure_notice.py` 3 条（直接调用两次失败、走 `write_report` 端到端不追加声明、固定说明判定）；另有 `test_generate_report_rendering.py` 与答案覆盖/声明门测试回归 171 条、对拍 11 条全过。

## 任务 4：追问通道

（待计划 105 收口后填）

## 任务 5：五处输出额度补齐

| 调用点 | 档位 | 迁移后（任务 3 时） | 任务 5 改成 | 说明 |
|---|---|---|---|---|
| `actions/agent_creator.py` `choose_agent()` | smart | 显式 `max_tokens=4000` | 删除显式额度，取 `cfg.smart_token_limit`（默认 65536） | 原默认 4000 会耗尽思考额度 |
| `stages/deep_research.py` `process_research_results()` | strategic | 显式 `max_tokens=4000` | 删除显式额度，取 `cfg.strategic_token_limit` | 仅第三处（提炼要点）改；前两处生成查询/计划保持 4000（计划 108 第 2 节只列五处） |
| `stages/image_generator.py` 图片概念规划 | fast | 显式 `max_tokens=4000` | 删除显式额度，取 `cfg.fast_token_limit` | |
| `stages/image_generator.py` `analyze_report_for_images()` | fast | 显式 `max_tokens=4000` | 删除显式额度，取 `cfg.fast_token_limit` | |
| `mcp/tool_selector.py` `_call_llm_for_tool_selection()` | strategic | 显式 `max_tokens=4000` | 删除显式额度，取 `cfg.strategic_token_limit` | |
| `config/variables/default.py` | — | `STRATEGIC_TOKEN_LIMIT=8000` | `65536`，更新注释写明依据（AGENTS 第 4 节、计划 101 实测） | Config() 未设环境变量时为 65536 |

任务 5 测试：`tests/tools/test_output_quota.py` 先写后实现——6 条用例（五处各一条 + 默认规划档额度一条），实现前 6 条全失败、实现后 6 条全过；替身提供商在额度小于 65536 时返回空正文、否则返回固定正文。
