# 计划 118 端到端验收说明（2026-12-22）

- 模型/接口：`deepseek-v4.1-flash`，`https://opencode.ai/zen/go/v1`；产品代码提交 `e7115ac`，运行起点 HEAD `29b1d8c`（运行期间只增加测试/文档/证据提交）。
- 后端路径：计划 99 脚本复制自 `outputs/plan99/evidence_149/`（固定放行事实核查 `stub_site`，只用于验收工装，不改产品）；两轮 719.7 秒、0 错误，任务记忆复用 7 条跳过检索。两轮时间线见 `backend_outputs/*/timeline.json`；后端事件日志副本 `task_*.json` 记录角色进度播报。
- LangGraph 路径：同脚本 LangGraph CLI（隔离 venv `.worktrees/plan99/.venv-langgraph`）；两轮 577.5 秒，报告 8847/8216 字，复用与会话字段正常。该入口直接编译图、不经过总编出口包装函数，因此没有 `timeline.json` 与 `costs` 字段；费用与时间线由后端/直接总编出口路径核对。
- 直接总编出口：`p170_direct_costs.py` 用同一固定样本、固定放行事实核查产物，调用 `multi_agents.main.run_research_task`；报告 9589 字，费用总额 1.04114 美元，8 个分项均大于 0，分项之和等于总额；`direct_outputs/*/timeline.json` 记录步骤与模型调用，`failure_timeline_check.json` 用假模型验证失败调用在时间线记 `failures=1`。
- 测试：确定性多智能体相关 72 通过；`pytest tests/memory -q` 647 通过；完整测试 `1332 passed / 6 failed`（6 条既有环境失败与基线一致，2 条联网日志测试按既有方式排除）。
- 独立复核：`independent_recheck.json`（独立子代理重跑测试并复算费用、时间线、两路径与形状审计，结论通过）；该文件标注了证据完备性保留项：LangGraph 路径无时间线/费用、直接 stdout 混编码、角色进度在事件日志副本中。
- 验收检查：`verify_result.json` 20/20 通过（13 项旧端到端检查 + 直接出口费用/时间线/失败记录/测试/角色日志等）。
