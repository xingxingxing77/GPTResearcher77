# 代码审查与修复记录（2026-12-21）

- 审查方式：superpowers `requesting-code-review` 独立子代理；范围 `6e15140..07ffbc2`；只读审查。
- 审查结论：With fixes；2 Critical、5 Important、5 Minor。

## Critical 修复

1. 计划 113 单子查询多检索器并行未接入真实路径：`_search_relevant_source_urls()` 改为 `executor.run_many(...)`；新增 `tests/stages/test_sub_query_concurrency.py::test_single_sub_query_runs_multiple_retrievers_concurrently`（3 个假检索器同时在跑，最大并发 3）。
2. 计划 118 多智能体角色调用费用恒为 0：`multi_agents/agents/utils/llms.py` 的单例 `ModelGateway` 绑定 no-op 成本回调触发统一入口计费；`tests/multi_agents/test_ma_gateway.py` 断言 `outcome.cost_usd == 0.5` 与 `TimelineSink.cost_summary()`。

## Important 修复

1. `ModelGateway.tools()` 忽略分档输出额度：`max_tokens` 默认改 `_TIER_DEFAULT`，未传时取分档配置；新增 `test_tools_uses_tier_default_max_tokens`（strategic=3000）。
2. MCP 客户端关闭：安装的 `langchain-mcp-adapters 0.3.1` 的 `__aexit__` 是同步方法且抛 `NotImplementedError`；`close_client()` 改为兼容同步/异步退出并容忍 `NotImplementedError`，最终释放引用；新增 `test_close_client_tolerates_removed_async_exit`；计划 112 第 7.4 节已更正。
3. 答案缺口闭环覆盖外部上下文：`writer.write_report()` 的 `_regenerate()` 保留 `ext_context`，只合并闭环新增片段；新增 `test_writer_closure_preserves_external_context`。
4. 多智能体总编遮蔽后端任务总线：`run_research_task()` 若已有任务总线则复用（只补挂/摘除本次时间线订阅者），不再替换后端总线；新增 `test_orchestrator_reuses_existing_task_bus`。
5. 对拍差异口径：`golden_harness` 假模型补合并规划提示词固定 JSON 返回；按 03 第 5.5 节更新 9 个非 doc 场景 `loop_golden`（context/report 与旧基线逐字节相同；差异见 `golden_baseline_update.md`）；`role_selection` 的 `agent_generated` 消息改为选角完成后发且保留智能体名；测试结束清理假实现状态避免跨测试污染。

## Minor 处理

- 计划 115 第 8.2 节补写“原始任务：{query}”占位并调整提示词位置；实现与计划一致。
- `PLAN_MERGED_CALL=false` 时不再写入 `plan_source`（恢复改动前行为）；对应单测已更新。
- `emit_progress()` 统一 `verbose_only=False`，保留非详细模式下的前端进度消息。
- 预热搜索仍按计划 114 任务 5 直接调 `SearchTool.run(store_in_cache=True)`，不产生工具事件/预算；已记入基线差异说明。
- 多智能体整图对拍的 `costs` 键真实模型端到端验收时检查（当前假模型对拍只校验原有字段）。

## 验证结果

- 审查修复后分组定向验证：`tests/stages tests/tools tests/test_gather_limited.py` 193 passed；多智能体相关 72 passed；`tests/context/test_loop_parity.py tests/context/test_golden_parity.py` 14 passed, 1 skipped；`tests/memory` 647 passed。
- 提交：`66213bc`、`e7115ac`、`2e0df37`（基线更新）。
