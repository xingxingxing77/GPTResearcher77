# 计划 100 阶段二证据说明（2026-12-17）

## 运行口径与读数

- 模型：`deepseek-v4.1-flash`，接口 `https://opencode.ai/zen/go/v1`，日期 2026-12-17。
- 基线代码：工作树 `E:\GPT Researcher\.worktrees\plan100-baseline`，提交 `7b3758958a2fe6707cbfe82466e3a02b78eccd93`（7b37589）。
- 改动后代码：工作树 `E:\GPT Researcher\.worktrees\plan100`，提交 `f48398f66f026d9168cf4257b92db61703fb60c7`。
- 同资料袋：`outputs/wm_eval_long/multiturn.json`（SHA256 `5a688d28…`），3 单元 × 3 轮；第 2 轮新检索排除 E1，第 3 轮排除 E1+E2。
- 基线批次：墙钟 602.3 秒，费用 0.362935 美元，全轮检索请求 21 次。
- 改动后批次：墙钟 757.2 秒，费用 0.29432 美元，全轮检索请求 21 次。
- 6 个复用轮次（3 单元 × 第 2/3 轮）：每轮覆盖记录 12 条（4 个子查询 × 3 个唯一来源）、唯一来源 3 个、仅渲染 3 次、去重 9 次、跳过检索 4、未匹配 0、冲突 0；目标事实 6/6（记忆必需 5/5、可推导 1/1）；报告中重复来源块 0。
- 弱证据/语义复用检查：改动后 6 个复用轮次快照均为 `weak_evidence.checked=4, detected=[]`、`semantic_reuse.gaps=0`、`llm_rewrite.enabled=false`；被覆盖子查询返回空上下文后未触发出把来源文本写回上下文的重复。基线同口径无弱证据检出。
- 确定性检查：`verify_result.json` 共 129 项全部通过（`verify_result_preliminary.json` 为检查口径修正前的留档）。

## 检查口径修正说明（未改产品代码与及格线）

首次 `p144_e_verify.py` 把每次复用轮次中的 1 次检索请求判为“被覆盖子查询仍检索”。核查资料袋日志与代码路径后确认：`plan_research` 在生成子查询前固定用原始查询做一次首检索器预热（计划 94 同口径；基线同样每复用轮次 1 次，且改动前后总检索均为 21 次），不属于复用收集阶段对被覆盖子查询的检索。检查脚本已改为：复用轮次检索日志只允许出现原始查询（至多 1 次），其余被覆盖子查询文本不得出现，且 `skipped_retrieval_count` 等于覆盖子查询数；修正后 129/129 通过。修正前后输出均保留在证据目录。

## 独立复核

- 复核角色：会话内子代理（非真人评分），只看 `expectations.json`、6 份目标轮报告/快照与资料袋文档，见 `independent_review.md`。
- 结论：6 个目标实例一致 6 个、不一致 0 个；未发现编造/冒充已答 0 处。
- 复核提出的疑点按原文保留在 `independent_review.md`（MT002 第 2 轮期限利差推断、MT003 第 3 轮“5 年累计补贴上限”标签、M3KP 代号标注、第 3 轮 References 重复复用标记、资料未提供栏表述、MT001 第 3 轮未写研究 ID 等）。这些属于既有报告生成/提示词表述问题或既有展示层行为，不在计划 100 改动范围内；本轮未改报告提示词、未重写报告。

## 证据文件索引

- `baseline/`、`after/`：两次运行的 summary、逐轮报告/快照/元数据、健康检查、资料袋日志与工作目录。
- `verify_result.json` / `verify_stdout.txt`：最终确定性检查；`*_preliminary.*`：修正前留档。
- `independent_review.md`、`independent_review_prompt.md`：独立复核结果与只读提示词。
- `preflight_health.json`、`ollama_preflight.log`、`baseline_e2e_stdout.txt`、`after_e2e_stdout.txt`：预检与运行输出。
- `MANIFEST.json`：本目录文件指纹。
