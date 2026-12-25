# 统一验证：loop_golden 基线与夹具更新说明（2026-12-21）

- 触发：计划 113/114 的并发/缓存改动、计划 115 合并规划与账本字段、计划 117 账本字段；按执行约定 03 第 5.5 节与用户“按有意义的方式继续”指示更新。
- 夹具更新：`tests/context/golden_harness.py` 的假模型补上合并规划提示词固定 JSON 返回，使默认合并规划路径被覆盖。
- 重录范围：`tests/context/test_loop_parity.py` 的非 doc 场景 9 个（retrieval_error、no_evidence、weak_evidence、llm_rewrite、session_reuse、memory_on、role_selection、answer_gap_rewrite、answer_gap_search）；`shared_url` 存档型黄金文件未改。
- 差异类别（全部 9 个场景的 context 与 report 与旧基线逐字节相同；两次独立运行结果一致）：
  1. 账本 task_memory 新增 `plan_source`、`plan_source_reason`、`answer_gap_closure` 字段（计划 115/117 有意新增）。
  2. 并发/预热复用改变来源入账顺序，引用编号与 evidence_refs 顺序变化；正文引用与报告文本不变。
  3. 前端消息与任务日志里的步骤/来源事件顺序随并发变化；计划 114 并行开始与预热缓存复用导致原查询少一次抓取前检索，费用读数相应下降。
  4. `role_selection` 的 `agent_generated` 消息改为选角完成后发出，内容保持智能体名。
- 结论：重录后 `test_loop_parity.py` 常态比对恢复全绿；旧黄金文件保留在 git 历史，旧证据目录未改。
