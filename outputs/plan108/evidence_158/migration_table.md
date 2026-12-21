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

（待填）

## 任务 4：追问通道

（待计划 105 收口后填）

## 任务 5：五处输出额度补齐

（待填）
