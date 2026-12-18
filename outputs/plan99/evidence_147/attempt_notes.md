# plan99 阶段二验收（evidence_147）：验收工装固定放行事实核查

- 用户 2026-12-18 决策：在验收工装里固定放行事实核查，继续验证工作记忆链路（不改产品代码/默认）；同时另行写预注册修复多智能体事实核查循环。
- 历史目录 evidence_143（PE02 默认 3 失败）、evidence_145（PE02 临时 6 失败）、evidence_146（PE07 默认 3 失败）只读保留。
- 本轮任务 PE07（full 形状，三项子问题均可答），恢复产品默认 max_fact_check_revisions=3；通过 stub_site/sitecustomize.py 在验收子进程中把 FactCheckerAgent.run 固定返回 {"fact_check_notes": None}；标记文件 stub_marker_backend.jsonl / stub_marker_langgraph.jsonl 记录实际注入的进程；产品 jar 代码未改。
- 验收目标仅为工作记忆链路：快照保存与字段、追问任务记忆引用、同会话继续研究复用与跳过检索、跨会话隔离、普通路径不回归；报告未经事实核查，报告内容质量/诚实性不作为本轮能力结论。
- 阶段一 6 项与普通路径冒烟结果同代码同模型沿用 evidence_145/146 记录（见对应文件）。
