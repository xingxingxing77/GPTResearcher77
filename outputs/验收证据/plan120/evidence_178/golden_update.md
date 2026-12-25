# 角色选择 golden 更新说明（2026-12-23）

- 改动：`PromptFamily.auto_agent_instructions()` 末尾追加通用约束（只选角色、不回答任务、只输出含非空 `server` 和 `agent_role_prompt` 的 JSON）。
- 对拍影响：`role_selection` 场景的 context / ledger / report 逐字节相同；只有 websocket 与 log 里的研究总费用行因提示词变长导致假模型估算成本变化（`0.0075850000000000015` → `0.00787`），已按当前基线重录 `tests/fixtures/loop_golden/role_selection.websocket.json` 与 `role_selection.log.json`，其他场景文件未动。
- 证据：`role_selection_golden_check.txt` 通过；完整测试 `1357 passed / 6 failed`（6 条既有环境失败）。
