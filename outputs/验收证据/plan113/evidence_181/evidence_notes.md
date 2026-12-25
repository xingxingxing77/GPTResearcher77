# 计划 113 验收记录（2026-12-24）

- 冻结代码：HEAD `db7e781`（产品代码最后改动 `260794a`；验收期间未改产品代码）。
- 定向测试（`targeted_tests_stdout.txt`）：`tests/test_gather_limited.py`、`tests/tools/test_executor.py`、`tests/stages/test_sub_query_concurrency.py`、`tests/stages/test_parallel_start.py`、`tests/stages/test_memory_recall_overlap.py`、`tests/stages/test_parallel_mcp_plan.py`、`tests/stages/test_warmup_search_reuse.py`、`tests/stages/test_shared_fetch_flow.py`、`tests/stages/test_render_once.py`、`tests/context/test_loop_parity.py`、`tests/context/test_golden_parity.py` 共 46 passed / 1 skipped（对拍全场景通过；`shared_url` 为存档型跳过）。
- 对拍：`test_loop_parity.py` 10 场景（含 `shared_url` 存档跳过）与 `test_golden_parity.py` 5 场景全过；并行改造后结果顺序与账本/上下文/报告/前端消息/日志原有事件一致。
- PE02 固定材料 2 遍（`pe02/`，模型 deepseek-v4.1-flash，2026-12-24）：run1 墙钟 210.4 秒、run2 291.2 秒，0 错误，报告 6316/7083 字；时间线总耗时 208.375/290.766 秒，模型调用 4 次（206.047/288.688 秒）。对照计划 106 基线（399.75 秒、模型 7 次 394.8 秒）：总耗时下降约 48%/27%，模型调用 7→4 次（选角色 0 次、规划合并 1 次、答案核对 1 次、写报告 1 次）。耗时只作记录项（2026-12-19 用户裁定），不作能力门槛。
- 限制：计划 113 的“改动前水平”未在旧提交上重跑，PE02 对照是计划 106 基线（2026-12-21，同模型 deepseek-v4.1-flash）；对拍基线在 113/114 代码落地后重录（`2e0df37`），本验收证明的是最终代码稳定与耗时读数，不是逐字节相对改动前。
- 独立复核：见 `outputs/unified_verification/evidence_183/independent_recheck_113_114.json`。
