# 计划 114 验收记录（2026-12-24）

- 冻结代码：HEAD `db7e781`（产品代码最后改动 `260794a`）。
- 定向测试（`targeted_tests_stdout.txt`）：含 `test_parallel_start.py`（选角色并行、取消与收尾）、`test_memory_recall_overlap.py`、`test_parallel_mcp_plan.py`、`test_warmup_search_reuse.py`、`test_loop_parity.py`（含 `role_selection` 场景）等 46 passed / 1 skipped。
- 对拍：`role_selection` 场景在 `ROLE_SELECTION=on` 回滚口径下与基线一致；`RESEARCH_PARALLEL=off` 依次执行路径由 `test_research_parallel_off_runs_role_before_research` 覆盖；选角色关闭（默认）的预期差异由 `test_role_selection_switch_off_matches_expected_differences` 覆盖。
- PE02 固定材料 2 遍（`pe02/`）：run1 墙钟 210.4 秒、run2 291.2 秒，0 错误；时间线三段：从开始到第一条检索开始（`plan.warmup_search` 0.016 秒 + `plan.merged` 13.453/11.203 秒）、写记忆（无 `memory.write` 步骤，计划 114 任务 6 按读数跳过）、写报告（`report.write` 75.0/90.172 秒）。对照计划 106 基线：选角色段 21.25 秒→0 秒（默认关闭选角色），规划段 3.703+8.062=11.765 秒→合并 13.453/11.203 秒，写报告 159.437 秒→75.0/90.172 秒。耗时只作记录项。
- 限制：PE02 对照为计划 106 基线（2026-12-21，同模型）；对拍基线在 113/114 代码落地后重录，本验收证明最终代码稳定与耗时读数。
- 独立复核：见 `outputs/unified_verification/evidence_183/independent_recheck_113_114.json`。
