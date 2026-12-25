# 计划 106 任务 6：PE02 时间线读数

- 日期：2026-12-21
- 任务：计划 102 固定材料 PE02（普通研究报告，网页套接字入口，`research_report`）
- 模型：deepseek-v4.1-flash（https://opencode.ai/zen/go/v1）
- 代码：提交 `5e09a9681567fd9e2f9fa10237fd146a5a405cab`（任务 5 之后、任务 6 未改产品代码）
- 墙钟：时间线 399.75 秒；网页套接字往返 401.6 秒；脚本总耗时 419.2 秒
- 产物：`timeline.json`、`task_log.json`、`report.md`、`run_summary.json`、`run/`（后端与资料袋服务日志）

## 每步耗时

| 步骤 | 次数 | 合计秒 | 占比 |
|---|---|---|---|
| `model` | 7 | 394.812 | 98.8% |
| `report.answer_coverage` | 1 | 199.922 | 50.0% |
| `report.write` | 1 | 159.437 | 39.9% |
| `agent.selection` | 1 | 21.250 | 5.3% |
| `plan.coverage` | 1 | 8.062 | 2.0% |
| `recovery.llm_rewrite` | 1 | 4.469 | 1.1% |
| `plan.sub_queries` | 1 | 3.703 | 0.9% |
| `recovery.weak_evidence` | 1 | 2.859 | 0.7% |
| `research.sub_query` | 5 | 0.048 | 0.0% |
| `plan.warmup_search` | 1 | 0.016 | 0.0% |
| `research.sub_queries` | 1 | 0.016 | 0.0% |
| `mcp.warmup` | 1 | 0.000 | 0.0% |
| `recovery.retry` | 1 | 0.000 | 0.0% |
| `recovery.variants` | 1 | 0.000 | 0.0% |
| `recovery.semantic_reuse` | 1 | 0.000 | 0.0% |
| `report.declaration` | 1 | 0.000 | 0.0% |

说明：`model` 是模型调用整段的耗时（与各业务步骤并行嵌套，不参与占比合计）；`research.sub_query` 嵌在 `research.sub_queries` 里。顶层步骤（去掉 `model` 与 `research.sub_query`）合计 399.734 秒，总墙钟 399.750 秒，差 0.016 秒。模型调用 7 次（时间线 7 次、后端日志 HTTP 请求 7 次），合计 394.796 秒，费用 0.54541 美元；模型调用占墙钟 98.8%。

## 判据对照

- 一次真实任务产出 `timeline.json`：是（见本目录 `timeline.json`）。
- 各步骤耗时合计不超过总墙钟：顶层步骤合计 399.734 秒 ≤ 399.750 秒（`model` 与 `research.sub_query` 是嵌套段，不计入合计）。
- 模型调用次数与日志一致：时间线 7 次，后端日志里 `chat/completions` 请求 7 次。

## 作废的第一次尝试

本目录 `discarded_first_attempt/` 是第一次误用多智能体入口跑出的结果（时间线里出现两次顶层研究与嵌套研究者，不是计划 106 要的普通研究报告），只作存档、不作读数。脚本已改为普通研究报告入口后重跑，本文件引用的是重跑结果。
