# 计划 116 阶段二 A 收口记录（2026-12-23）

- 用户 2026-12-23 批准阶段二 A：去掉默认的选角色模型调用，直接用默认角色文字；回滚开关 `ROLE_SELECTION`，默认 `off`，设 `on` 回到每次调用模型。
- 代码提交：`260794a`。改 `gpt_researcher/agent.py`（`role_selection_enabled()`、开关 off 时用默认文字并写 `agent_selected` 日志）、`actions/agent_creator.py`（提取 `DEFAULT_AGENT_NAME`、`DEFAULT_ROLE_PROMPT`，`handle_json_error` 共用）、`config/variables/{base,default}.py`（`ROLE_SELECTION` 默认 `off`）。
- 测试：`tests/stages/test_role_selection_switch.py` 9 条全过；`test_parallel_start.py` 显式设 `ROLE_SELECTION=on` 保留计划 114 并行/取消用例；`test_loop_parity.py` 对拍基线固定 `ROLE_SELECTION=on`（旧行为不变），新增开关关闭时与旧基线只差 expected 之处（`agent_generated` 固定名、费用少一次调用）的测试；`pytest tests/stages tests/context` 198 passed/1 skip；`tests/memory` 647 passed；完整 `pytest tests`（排除既有 2 条联网日志测试）**1369 passed / 6 既有失败**。
- PE02 冒烟 × 2 遍（`pe02_smoke_run1/2.json`）：都 `ok=true`，`agent_select_role_calls=0`、无 `agent.selection` 步骤，角色为默认角色文字；报告 4421 和 7125 字，无错误。
- 固定材料回归（`results/`，从 `outputs/plan112/evidence_169/` 复制脚本与材料）：14 道常见追问题全部 200、无空回答、每题模型 1 次/搜索 0 次；4 道无密钥题全部 200、如实无搜索；4 道有密钥替身题全部 200、模型 2 次/搜索 2 次。固定题集回归尚未重跑（复用 111/115/117 统一批次的门 2，待模型接口稳定后执行）。
- 词面反查 `word_audit.json`：96 个考题词，命中计划编号“116”在注释中（不是考题词），通过。
- 检查结果：`verify_result.json` 全过；`MANIFEST.json` 见目录。
