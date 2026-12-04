# 交接卡：GPT Researcher / 长期记忆——全量 300 基线重评完成，机制修复线收束

> 本卡是快照：事实以仓库证据为准，意图以最新用户明确指令为准；冲突写进 §11。

---
card_version: 12
project: GPT Researcher 长期记忆评测
updated_at: 2026-12-01
from: {agent: 接替轮（工作记忆评测线）}
to: any
reason: handoff
status: active
---

## 0. 接替方引导（先读这 8 行）

- **最新进展见 §15：工作记忆评测 P2.5 + P2 全量基线已完成（40/40 正常），报告 90 已出。**
- 本轮完成：用户排序第 1 项**全量 300 题答案基线重评**（修复后干净基线）。结果：召回层客观聚合=单证据 80/80、双证据齐备 **78/80**（旧基线 68，+10）、无关题零误召回 80/80、空答案 0、编造 0；同评估员配对=双块答案分 **+0.0437 真实提升**、单/部分/无关持平。
- 评估员口径已按用户裁定变更：**不再调云端大模型，改会话内子代理盲评**（新旧 600 条混洗匿名、10 批、同提示词）。跨轮答案分对比只认同评估员配对差；云端评估员两轮间宽严漂移已钉死（同内容答案 ±0.1~0.7 摆动），其历史读数仅作漂移证据。
- 两轮累计提交：plan/57 年门复合题放宽（`d6c1733`，tag `memory-yeargate-release-r1`）→ 全量重评（`ef9202a`，tag `memory-full300-rescore-r1`）。开发线（12 条失分机制）已收束。
- 必须先读：`AGENTS.md` → `量化评测/89-…r1-2026-11-28.md` → `量化评测/88-…r1-2026-11-28.md`。
- 接替方必须重核：HEAD/分支（`dev`/`ef9202a`）、三服务（空闲会退出）、云端库容 243。
- 当前无在途任务。用户四项排序里的第 3 项（Z244/Z255 误召回观察）与第 4 项（观察项）继续不投入；新方向必须由用户指定。
- 不要做：单题特判、换判定模型、开选择器/兜底、整包合并 expanded3、push、自动转接会话、用云端大模型当评估员（用户已裁定）。
- 失效条件：HEAD/分支变化、库容变化、服务重启、用户新指令。

## 1. 目标、约束与最新用户意图

- 目标（AGENTS §0.5）：长期记忆产品能力的通用机制改进；评测/工装/报告是验收手段。
- 用户 2026-11-28 两次指令：「按建议推进」（四项排序，第 2/1 项已完成）＋「评估员不要使用云端大模型，你自己在这个会话中开启多个子代理」（已执行并回写 AGENTS §3.5）。
- 约束：改产品行为先 `plan/` 预注册；判据先写死；不 push；凭据只在 `.env`。

## 2. 工作区与版本

| 仓别名 | 路径 | 分支/head | 未提交产物 | 备注 |
|---|---|---|---|---|
| 主仓 | `E:\GPT Researcher` | `dev` / `ef9202a` | 仅 `.agent-handoff/STATE.md`（本卡） | `outputs/` gitignore，脚本/数据 `git add -f` |

本轮提交：`444522a`（工装加固）、`ef9202a`（全量重评数据+报告 89，tag `memory-full300-rescore-r1`）。

## 3. 已核实状态（命题 / 证据 / 时间）

| 命题 | 证据指针 |
|---|---|
| 160 双证据失分 12 条根因=年门误杀复合题；修复已上线默认（MEMORY_YEAR_GATE_RELEASE 开关） | 报告 88、plan/57、tag memory-yeargate-release-r1 |
| 全量 300 重评召回聚合：单 80/80、双齐备 78/80、无关零误召回 80/80、部分零交付 3/60（Z164/Z207/Z209，两轮一致的真实行为） | `rescore_full/answers.json`（memory_ids 字段）、报告 89 §0 |
| 同评估员配对：双 +0.0437（涨 35/平 31/跌 14，top_up=Z137/Z135/Z109/Z088）、单 +0.0075、部分 +0.0033、无关 +0.0125 | `rescore_subagent_eval/computed_subagent.json` |
| 云评估员漂移证据：同内容答案跨轮摆动（单 −0.076、部分 +0.146 且 60 题全涨零跌） | `rescore_full/ratings_part1-3`（新包云评）vs `rescore_full_report83_baseline/ratings_part1-3`（旧包云评） |
| 新基线绝对值（子代理评估员）：单 0.9075 / 双 0.9125 / 部分 0.8283 / 无关 0.8687；≥0.75：76/80、79/80、51/60、80/80；编造 0 | `computed_subagent.json` |
| 门 2 固定集 23 题 + 新 10 题全过（plan/57 验收） | `gate2_fixed_set_after_plan57.json` |
| ARK 时段故障风暴：判定期 fail-closed 空交付/作答空文本不抛异常，4.5 小时跑批出现两波（Z008-Z024、Z201-Z220），补采全部恢复 | 报告 89 §1、p127_b、AGENTS §9 已回写 |

## 4. 接替方必须重核

- HEAD/分支、三服务（空闲会退出；重排器必须带 RERANK_MODEL_DIR/HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE 用 PowerShell 显式传，否则模型加载失败 503）、库容 243。
- 若再跑全量或长跑批：先提交代码、冻结 SHA、直块/部分块零交付行必须换连接补采复核（ARK 故障风暴不抛异常）。

## 5. 未完成事项（按用户价值排序）

1. 无在途任务。用户四项排序全部收束（第 2 项诊断+修复=报告 88；第 1 项全量基线=报告 89；第 3 项 Z244/Z255 观察、第 4 项观察项=不投入）。
2. 观察项：选择器/兜底关闭（工程门未过）；复合题最坏判定约 112–150 秒；Z244/Z255 误召回 1/80 轮换属判定波动。
3. 可能的后续（均需用户指定方向 + plan/ 预注册）：评估员争议题双人复评、Z093/Z125 第二卡判定波动的机制归因（仅当用户提出）。

## 6. 评估员操作要点（子代理盲评，2026-11-28 起的口径）

- 构包：`p127_d_build_subagent_eval.py`（新旧混洗、固定种子 20261128、匿名 E001-E600、10 批各 60）。
- 评分：会话内并行开子代理（注意并发上限，10 个同时会被拒，建议 ≤3 个在跑、错峰补位），每个子代理读 chunk 文件、按 score_prompt 口径打分、Write 回 ratings_chunk_NN.json。
- 汇总：`p127_e_compute_subagent_eval.py`（分块统计 + 同评估员新旧配对差）。
- 盲评包与映射都在 `rescore_subagent_eval/`（blind_map.json 供还原 pkg/qid）。

## 7. 阻塞与共享资源

- 同 v8：服务空闲会退出；多会话动共享服务先在卡上声明；凭据只在 `.env`（ARK_API_KEY、MEMORY_QDRANT_URL、QDRANT_API_KEY）。

## 8. 不要重复的动作 / 已否决路径

- v8 §8 全部条目继续有效。
- 新增：不要用云端大模型当评估员（用户裁定）；不要把云评估员历史读数当基线对比口径。

## 9. 环境陷阱（复验 + 本轮新增）

- v8 §9 全部条目继续有效（代理变量清空、PowerShell 显式传重排器环境变量、`.venv` Python、CJK 不走控制台、memory_id≠点 ID、error 补跑、Qdrant 连接重置需换新连接）。
- 新增：ARK 时段故障风暴（判定 fail-closed/作答空文本，不抛异常）——直块/部分块零交付行必须换连接补采复核；作答空文本可单行补答（同口径第三次调用）。
- 新增：子代理并发上限——10 个同时启动会被拒（user concurrency limit exceeded），错峰每波 ≤3 个。

## 10. 产物与提交指针

- HEAD：`ef9202a`（dev）；tag：`memory-yeargate-release-r1`、`memory-full300-rescore-r1`。
- 报告：`量化评测/88`（年门修复）、`量化评测/89`（全量基线）。
- 脚本：p118_a（加固版全量重评）、p127_a/b/c/d/e（打分/补采/盲评包/汇总）。
- 数据：`rescore_full/`（新包+云评估员 ratings 留档）、`rescore_full_report83_baseline/`（旧基线归档）、`rescore_subagent_eval/`（子代理盲评全套）。

## 11. 未知项与失效条件

- 未知：子代理评估员自身的批间波动（本轮 10 批混批已天然分散，未单独量化）；部分块 ≥0.75 的 51/60 中 9 题的具体缺项。
- 失效条件：HEAD/分支变化、库容变化、服务重启、用户新指令。

## 12. 2026-11-30 接替轮复核实录（未跑批、零产品改动）

- HEAD/分支未变：`dev`/`ef9202a`；工作区仅本卡未跟踪。
- 云端 Qdrant 连通：**15 集合**（迁移时 14；新增 `gptr_write_ab_fixed_20261120`，11-20 回滚演练产物，2 点）；`gptr_memory_eval_v4_expanded2`=**243** 与基线一致。另存在 0 点的 `gpt_memory_eval_v4_expanded2`（少一个 r，全仓无引用，疑似历史误建，未处理）。
- 重排器 8081、Ollama 11434 均未运行（空闲退出，端口无监听）；本轮未跑批，未拉起。
- 门 1：`pytest tests/memory` **158 全绿**。报告 88/旧卡"163"为误记：plan/57 前 153（150 defs + 3 参数化），加 5 个年门测试后 158，git 历史中从未出现 163；AGENTS §1 已改 158。
- 门 2 固定集按 AGENTS §2 枚举实为 **23 条目**（4+3+4+1+10+1），`gate2_fixed_set_after_plan57.json` 23 案例 = 22 通过 + 1 豁免（H26）；交接简报中的"24"应为口径误差。
- 报告 89 数据指针省略了前缀：实际在 `outputs/memory_eval_v4/frozen/work/rescore_full{,_report83_baseline}/` 与 `.../rescore_subagent_eval/`。抽查 `computed_subagent.json`（600 条评分；双 0.9125/单 0.9075/部分 0.8283/无关 0.8687；编造 0）与 `answers.json`（300 条）均与报告一致。
- v8 考卷 SHA 复核：`frozen/work/frozen_set_v8.json` = `23204d17…`，与 manifest 一致。
- AGENTS §3.1 健康检查口径已同步为"15 集合、expanded2=243"。

## 13. 2026-12-01 工作记忆评测开线（plan/58，用户指定先做）

- 方向：用户 2026-12-01 指定"工作记忆先、短期记忆后"；plan/58（工作记忆评测体系）与 plan/59（短期记忆，未启动）已提交。
- P0 已完成（提交 `eaa78e8`）：脚本 `p130_a/b/c`（造卷/资料袋服务/运行器），WM001 smoke + V2/V3 探针全部通过；README 级发现：smoke 报告命中了全部要点，但 950 兆瓦、37 亿元两条干扰事实也进了正文（M2 有真实信号）；V2 报告对缺失要点做了主体声明；V3 为 124 字诚实拒答。
- P1 已完成：冻结卷 WM001–WM005（tasks.json SHA `a5676a58…`），pilot 6 单元 × 2 遍 = 12 跑全部正常结束，总成本 **$2.53**（上限内）。判分：**12/12 合格**、两遍要点断点差全 0、零编造、零串台、零异常；要点可用事实全"成功"，V1/V2 缺失要点按设计记"检索漏"并全部按主体声明；干扰事实提及 10/12 次但**错误归属 0**（M2 已拆"提及/误用"两项）。
- 执行期对判分器的修正（均为评测工装内，产品不动）：别名数字边界（`20亿元` 不再命中 `320亿元`）、拒答词补"无法核实/资料缺失/不存在"等、缺口声明改按要点维度模式匹配、M2 拆分提及与错误归属；plan/58 M7 补 V3 不判长度（P0c 实测为诚实拒答）。
- P0+P1 累计花费 ≈ $3.19。下一步：P2.5 工作台壳读数（2 条，scratch 集合已批）→ P2 全量基线（需扩到 20 条任务）。
- 环境：ARK（`ARK_BASE_URL` + `/v3`，glm-5.3-flash）+ Ollama bge-m3（1024 维）；重排器/Qdrant 本线不需要。`.env` 有 `TAVILY_API_KEY`，短期记忆线驱动器必须先摘除。
- 待办：P1 判分与读数、P2 基线（20 条）、P2.5 壳读数（scratch 集合已获批）；plan/59 等用户指令。

## 14. 2026-12-01 接替轮：P2.5 工作台壳读数完成（工装，未提交）

- 环境：接替时 Ollama 未运行，已用 `ollama serve` 后台拉起（11434，bge-m3 1024 维）；云端 Qdrant 200/15 集合/expanded2=243；资料袋服务 8766 由本会话临时拉起，P2.5 后已停。
- 工装改动（仅 `p130_c_wm_runner.py`）：新增 `--memory` 开关（MEMORY_ENABLED=true + MEMORY_COLLECTION=wm_eval_scratch + 每任务 MEMORY_SCOPE，显式打印 MEMORY_QDRANT_URL）；meta 新增 `task_state`（TaskState 只读快照）。产品代码零改动。
- 云端新建 `wm_eval_scratch`（1024 维 Cosine），跑 `WM001/WM002` smoke 各 1 次（`--out-root p2.5`）：两题均 4 条子查询登记、状态全 `pending`、evidence_refs 填充 0、learnings 0、open_questions 0；写入 2 点、作用域各自隔离（`wm_eval_scratch_wm001/002`）；成本 $0.29 + $0.18，墙钟 378s/248s。
- 清理：已删除 `wm_eval_scratch` 并回读确认不存在（集合总数回到 15）。
- 结论（壳读数，非能力读数）：工作台只有登记、无状态流转/证据引用/学习要点，与 plan/58 §2 静态判断一致。
- 下一步：P2 全量基线——冻结卷需从 5 条扩到 plan/58 §5.1 的 20 单元口径（15 常规 + 2 V1 + 2 V2 + 1 V3；V2/V3 为运行时注入场景），扩卷=新 SHA；然后 20 单元 × 2 遍。

## 15. 2026-12-01 接替轮：工作记忆 P2 全量基线完成（报告 90）

- 冻结卷：17 任务 / 100 文档，SHA `90fcf0651a2c7e554729c7c063a2e6806ce1807ad2522fe90419134c81a626e9`（WM001–WM005 原文未动，P1 旧卷备份 `work/p1/frozen_p1_*`）。
- 跑批：20 单元 × 2 遍 = 40 跑，**40/40 正常**，零异常/零崩溃/零空交付（V3 按设计 125 字诚实拒答）；总成本 **$9.409**（第一遍 4.870 / 第二遍 4.539），墙钟合计 166.3 分钟；两遍断点差全 0，未触发第三遍。
- 主读数（报告 90 §2）：200 个要点实例 = 可得 174/174 成功（S2→S3→S4 全真）+ 缺失 26/26 检索漏（注入卷设计缺口）；装配漏 0、报告漏 0；计划覆盖率 100%；rescue 0。
- 辅助：V1 4/4、V2 4/4、V3 2/2 合格；编造 0；串台 0；M4 冗余均值 0.652（0.556–0.75，N=38）；M2 提及 36/40 跑，机器错误归属 3/40 跑经人工复核**全为假阳性**（跨句对比 / 数值撞车 / 简称未匹配），真实错误归属 0。
- P2.5 壳读数：两题各 4 条子查询全 `pending`、evidence_refs 0、learnings/open_questions 0，写入 2 点作用域隔离；scratch 集合已删除并回读确认。
- 工装：新增 `p130_e_wm_batch.py`；`p130_a` 扩卷+质量校验；`p130_c` 加 `--memory` 壳读数；`p130_d` 摘要标题改通用。产品代码零改动。
- 已知局限：本基线只覆盖单次研究/固定资料袋/无追问/无重规划路径；工作记忆价值场景未压测，是否建系统需用户裁决 + 预注册。plan/59 未启动。
- 服务状态：Ollama 11434 由本轮拉起，保持运行；资料袋 8766 跑完已停；云端集合 15（scratch 已删）。
- 当前无在途任务；下一步等用户指定（P3 结论/plan59/其他方向）。

## 16. 2026-12-03 接替轮：工作记忆长任务/多轮基线（plan/60，报告 91）

- 用户指令：先补长任务/多轮评测，不改产品，再汇总开发；方案经审批后执行（pilot 后经同意把长任务卷从 6 篇证据文档调为 9 篇）。
- 长任务卷：`outputs/wm_eval_long/frozen/`（LT001/LT002，2 任务/24 文档，SHA `e08c1c88…`），9 要点/9 证据/3 干扰；部分失败卷排除 E7。
- 多轮：复用 WM001/WM003/WM010，3 题 × 3 轮；第 2 轮排除 E1、第 3 轮排除 E1+E2；每轮新实例、不传上一轮报告。
- 跑批：25 跑全部正常（长任务 6 + 补跑 1、多轮 18），零异常；并行：多轮 3 单元、长任务 2 单元，日志按 run_id 隔离。
- 读数（报告 91）：长任务两遍主数据 S1 48/54、S2=S3=S4 38/54；16 个缺口 15 个声明、1 个静默漏、编造 0；LT001_v2 三遍 S4 8/6/8。多轮 12 个目标：诚实声明 10、间接推导 2（MT002 t2 由 E2 倒推）、无依据 0、静默漏 0、跨轮复用 0；跨轮重复检索 37.5%–42.9%。
- 工装：p130_b/c 扩展多卷/排除/phase/run_id；新增 p131_a/b/c/d（造卷、多轮并行批跑、判分、长任务并行批跑）；识别词正则扩展到 LT；多轮增加"间接推导"类。
- 成本：最终数据 $6.19（长任务 1.90 + 多轮 4.29），pilot 另计约 $1.36。
- 结论：产品单轮长任务检索覆盖是瓶颈、缺口声明基本诚实但会静默漏；多轮无跨轮工作记忆（复用 0）。开发建议见报告 91 §8，需用户裁决 + plan 预注册，本轮未动产品代码。
- 服务：Ollama 11434 保持；资料袋 8766 跑完已停；云端集合未动（15）。

## 17. 2026-12-03 工作记忆 P0：状态机 + 证据台账（plan/61，报告 92）

- 用户确认：P0 只记账、不承诺提分；验收线"成绩不降、状态可读"；12 跑子集；默认开关关闭；P1 补查前必须先区分"检索真故障 vs 无资料"。
- 代码：`context/model.py`（SubQueryStatus attempts/fail_reason/zero_reason、EvidenceRef、TaskState.evidence）、`context/research_context.py`（begin/finish/link/gap）、`stages/researcher.py`（`_process_sub_query` 接线）、`config/variables/{base,default}.py`（`WORKING_MEMORY_LEDGER` 默认 False）。
- 测试：`tests/memory/test_working_memory_state.py` 5 个；门 1 **163 passed**。
- 验收（12 跑子集）：48 子查询 **0 pending、48 done、evidence_refs 100%、台账 48 条、引用缺失 0、错误 0**；长任务 22/27（91 同子集 19/27，未降）、静默 0、编造 0；多轮机器 1 条静默经人工复核为判分器漏判的诚实声明，真实静默 0、无依据 0、复用 0；成本 $3.213（基线 $3.218）、墙钟中位数 +4.1%。
- 工装：p130_c/p131_b/p131_d 加 `--working-memory` 与 `--out-root`；新增 `p132_a_p0_state_audit.py`。
- 已知限制：`zero_reason` 目前只能记 `unknown`/`processing_error`，HTTP 500 与"无资料"不可区分；P1 前置门（plan/61 §6.5）未过不得做自动补查。
- 默认开关保持关闭；是否开启待用户裁决。下一步：P1 前置门（失败信号透出）或按用户新指令。

## 18. 2026-12-03 P1 前置门：检索失败信号透出（plan/62，报告 93）

- 用户决策：工作记忆默认开关 **开启**（`WORKING_MEMORY_LEDGER=True`），开关只作回滚（env false）；先解决"HTTP 500 被吞"再谈 P1。
- 代码：`CustomRetriever` 加 `error_signal/last_error`（500/超时/JSON 失败记录后仍返回 []，不抛不重试）；`stages/researcher.py` 用 ContextVar 收集检索错误；`SubQueryStatus.retrieval_errors`；`zero_reason` 区分 `retrieval_error/no_evidence/unknown/processing_error`。
- 验收（3 跑，$0.309）：V3 全 500 → 4/4 `retrieval_error`、`retrieval_errors=HTTP500`、报告 125 字诚实拒答；200 空结果 → 4/4 `no_evidence`、无错误；正常 LT001 → 4/4 证据引用、`zero_reason` 空、S1–S4 8/9、静默 0、编造 0。
- 门 1：**168 passed**（163 + 5 个信号/判定测试）。
- 工装：`p130_b` 加 `empty_all_subquery`；`p130_c` 加 `empty` 场景与 `retrieval_errors` 采集；`p132_a` 统计检索错误。
- 已知限制：只有 CustomRetriever 有 `error_signal`；其他检索器仍可能记 `unknown`，P1 不对其补查。P1 只允许 `retrieval_error` 触发补查。
- 产物：报告 93、commit/tag `memory-wm-retrieval-signal-r1`；默认开关 True，回滚 false。下一步：P1 预注册（瞬时失败卷 + 补查上限），等用户指令。

## 19. 2026-12-03 P1 缺口补查（plan/63，报告 94）

- 用户批准按方案执行；只对 `retrieval_error` 补查一次，原查询、不改答案。
- 代码：`_plan_retry_sub_queries`（retrieval_error 且 attempts<2，最多 3 个）；gather 后补跑并替换上下文；新增 `WORKING_MEMORY_RETRY` 默认 False。
- 验收（4 跑，$0.579）：瞬时失败（每 sq 首次 500）→ 3/3 恢复、1 个达上限保持 retrieval_error、报告 S4 5/5；V3 全 500 → 补 3 次仍全 retrieval_error、125 字拒答、无编造；200 空结果 → 0 补查、4/4 no_evidence；正常 LT001 → 0 补查、4/4 证据、S1–S4 8/9、静默 0。
- 门 1：**172 passed**（168 + 4 个补查测试）。
- 工装：p130_b 加 `fail_once_per_subquery`；p130_c 加 `--working-memory-retry`/`transient`；p132_a 统计补查/恢复。
- 默认开关：`WORKING_MEMORY_RETRY=True`（验收有效即默认开启；开关只作回滚，env false）。AGENTS §5 已加规则：新功能不设默认关闭开关。
- 产物：报告 94、commit/tag `memory-wm-retry-r1`。下一步：P2 跨轮记忆（复用 0/12）需会话级设计；或用户新指令。

## 20. 2026-12-03 P1.5 查询变体补查（plan/64，报告 95）

- 用户批准按方案执行；只对 `no_evidence` 做规则变体（去时间/问句、补实体），不调 LLM、不改答案。
- 代码：`_build_query_variants`/`_plan_variant_retries`；`_process_sub_query` 支持 `state_text/search_query`；`WORKING_MEMORY_QUERY_VARIANTS=True`。
- 验收（4 跑，$0.815）：查询措辞卷 3/3 恢复、S4 5/5；资料真缺 0 恢复、有界（3 缺口各 1 变体）、保持 no_evidence；正常卷 0 补查，两跑 S4 6/9 与 8/9（计划/检索波动，非变体回归）。
- 门 1：**178 passed**（172 + 6 个变体测试）。
- 工装：p130_b 加 `empty_if_year`；p130_c 加 `query_miss` 场景与 wrapper 透传；p132_a 统计补查/恢复。
- 默认开关：`WORKING_MEMORY_QUERY_VARIANTS=True`（验收有效即默认开启；回滚 env false）。
- 产物：报告 95、commit/tag `memory-wm-query-variants-r1`。下一步：P2 跨轮记忆需会话级设计；或用户新指令。

## 21. 2026-12-03 计划覆盖账本 + 补充规划（plan/65，报告 96）

- 用户指令：先解决“长任务 9 件事只想到 89%”，按 plan/65 方案开发；新功能验收有效即默认开启。
- 代码：`FacetStatus`/`TaskState.facets`；计划后一次 FAST_LLM 覆盖检查（60s 超时）；≤2 条补充子查询；LLM 漏补时按“实体+年份”规则兜底；`WORKING_MEMORY_PLAN_COVERAGE=True`（回滚 env false）。
- 关键口径修正：S1 = 计划器子查询 + 补充子查询（records 中 `unknown` 角色），不含 original；基线无 unknown 角色，旧 S1 不用重算。`plan_coverage` 计入 `supplemented`。
- 验收（现有长任务 6 跑 ×9 要点）：S1 **48/54 → 54/54**，S4 **38/54 → 41/54（+3）**，静默 1（持平），编造 0；成本 $1.677 → $1.8014（+7.4%，≤15%），墙钟 p95 386.6 → 328.5s（-15.0%，≤20%）；补充 5 条、最多 2/任务。
- 留出卷 LT003/LT004：S1 **17/18 → 18/18**，S4 **11/18 → 13/18（+2）**，静默 2 → 0，编造 0；但 2 跑成本 +35.0%、单跑墙钟最大 +47.7%（含一次 120s 流式卡顿），预算结论以主集为准。
- 正常单轮 WM001/3/4：S1/S4 全 5/5（P2 同单元基线 5/5），补充 0，编造 0；成本 $0.8592（-10.7%）。首轮并行时 WM001 覆盖检查 30s 超时，改 60s 后顺序重跑账本 1.0。
- 故障分诊：覆盖检查调用 11 次，解析失败 0，30s 版本超时 1（9.1%，低于 20% 停止线）；LT002 第 2 遍 LLM 查出 4 个未覆盖方面却给 0 条补充，规则兜底补 2 条后 S1 9/9。
- 门 1：**186 passed**。产物：报告 96、commit `7605a97`/`616b17e`/`06093ae`/`eba9d9a`、tag `memory-wm-plan-coverage-r1`；数据 `outputs/wm_eval_long/work/pc_main6` 等。
- 下一步：按 plan/66 做 L2/L3 检索缺口（weak_evidence、证据语义复用、有界 LLM 改写）；先造卷采基线，不碰主库。

## 22. 2026-12-04 计划覆盖 r2：形状无关兜底 + 账本三态 + 未覆盖声明（plan/65 r2，报告 97）

- 用户裁定（本轮新增，已入 AGENTS §0.5.7）：**禁止自出题自答**——题型形状（含"实体+年份+指标"骨架、指代词表）不得进产品规则；造卷子代理**模型固定 Qwen3.8-Flash**；验收期间改产品代码读数作废。r1 的年份分组兜底与指代词表已删。
- 代码：兜底=方面原文直搜（归一化判等→链接，≤2 条，无词表无拼接）；检查失败路径同走兜底并记 `source=fallback、measured=False`；`plan_coverage` 未测量返回 None；`derive_facet_evidence` 把计划层/证据层分开记账；报告末尾确定性"未覆盖/未完成方面"声明；P1.5 `_QUESTION_RE` 移除 的/和/及/与；源头把关（120 字截断、facets≤12、关键词≤8）。门 1 **195 passed**。提交 `a7a3a26`、`162cea8`。
- 形状卷 SH01–SH05：独立子代理（Qwen3.8-Flash）按形状规格生成，主代理只核对格式/SHA/实体零重叠；SHA `2032d2bf…`；关闭基线 S1 15/20、S4 17/20（提交 `2d9d6e6`、`a038472`）。
- 验收（19 跑，约 $4.6）：**长任务 S1 50/54（线 52）✗、S4 36/54（线 40）✗**（S4 在波动带 36–41 内，LT001 检索偏衰；S1 缺口=LT002 卡 cap，删年份合并规则的真实代价）；留出 S1 18/18 ✓、S4 11/18 ✗；形状卷 S4 ≥基线 5/5 ✓、S1 ≥基线 4/5、编造 0、未覆盖 100% 有账；正常卷 5/5×3 ✓；故障注入（timeout/garbage）✓；自然兜底 12.5% ✓；恢复率 **14/14**；静默 0（基线 1）。预算：长任务成本 +3.0%、p95 +8.8% ✓。
- **判定：部分达标 → 按预注册记"不采纳"，未打 tag**；报告 97 §6 列 A（接受现状）/B（允许方面原文拼接）/C（提 cap）/D（env 回滚）四选项待用户裁决。
- 已知残留：变体串有"、"标点残留（P1.5 瑕疵）；补充查询→变体路径未实测触发（本轮补充首搜全中）；三泳道并行时覆盖调用仍会 60s 超时（并发预算另议）。
- 服务：Ollama 11434 本轮拉起（kcoklslczf）；资料袋 8766 运行中（hwmsgzdeyf，含 4 个冻结卷）；云端 Qdrant 未动。

## 23. 2026-12-04 plan/67 Phase 1 pilot 诊断（形状卷 v2 + 领域题组 v1，报告 98）

- 范围：1A 24 跑（6 形状×1 题×2 遍×2 状态）+ 1B 8 跑（4 领域×1 题×2 状态），32 跑/176 事实，$8.1354；`working-memory only`、长期记忆卡关闭；产品代码零改动。卷 SHA：shape `a4120fc3…`、domain `a523fff5…`、holdout `8a64d303…`（未跑）。
- 1A：off/on S4 **40 vs 39**、S2 42 vs 43；按 §5.1 方向定义 4/6 形状正向（multi 6=6、normal 6→7、open 0=0、vague 11→12），no_financial 10→8、no_year 7→6 不正向；open_ended S2 仅 2/10、S4=0，是检索瓶颈。
- 1B：off/on S4 **12 vs 11**；agriculture/finance/nutrition 两状态完全相同，technology 3→2；finance_control S2 2/6 主因检索/资料。
- 漏斗合计：S1 63/176、S2 110/176、S3 110/176、S4 102/176；S2→S3 零丢失；机制静默 8（open_ended 4、no_year 2、technology DM107 F3 跨状态 2）；诚实未命中 0；错上下文 1、编造 1（SV201 on p1 F1）。
- 工程噪声：覆盖检查 60s 超时 1A on 4/12、1B on 3/4（并行 4 泳道），on 臂只有 1A 8/12、1B 1/4 真正跑 LLM 检查；fallback 补 8+2 个方面、10/10 找回（task_state 字段）。配对差是混合路径，不能代表覆盖检查完整效果。
- 声明精确率：1A 宏观 0.635/微观 3/17、1B 2/2；事实级代理噪声，不能当产品结论。
- 判定：Phase 1 不判产品通过；按 §7.1 **不扩全量**。下一步先修工装（覆盖检查降并发或超时 120s、open_ended 检索/S2、p134 补 20 条人工 fixtures + parametric_leak + 方面级声明匹配），再二选一：A 重跑 pilot（约 $8–9）或 B 直接写 Phase 2 预注册。Phase 2 未启动、需用户批准。
- 产物：报告 `量化评测/98-plan67-Phase1诊断-2026-12-04.md`；数据 `outputs/wm_eval_shapes_v2/work/{p67a,computed_p67a}`、`outputs/wm_eval_domains/work/{p67b,computed_p67b}`；判分器 `p134_a_compute_plan67.py`。

## 24. 2026-12-04 plan/67 Phase 1 pilot 复跑（方案 A，报告 99）

- 工装修复：`p135` 批跑默认 **2 泳道**、支持 `--resume` 与逐单元异常捕获、补 `--working-memory` 落账本；`p134` 声明只认声明小节（无小节=未声明）、补 parametric_leak/方面级声明（同一资料文档作方面代理）、补 21 条夹具（门 1 **216 passed**）；`p135_b` 从日志审计覆盖来源。产品代码零改动，卷 SHA 未变（shape `a4120fc3…`、domain `a523fff5…`）。
- 范围：1A 24 跑 + 1B 8 跑，32 跑/176 事实，**$7.6735**（1A $5.9467、1B $1.7268）。
- 覆盖超时：on 跑 **4/16 fallback**（1A 3/12、1B 1/4；4 泳道旧跑 7/16）；成功跑耗时 15.2–41.5s，已贴近产品 60s 上限。结论：瓶颈是产品 60s 超时 vs 思考模型尾部延迟，工装侧无空间，需产品预注册。
- 1A：off/on S4 **38 vs 34**、S2 42 vs 41；3/6 形状按方向定义正向（multi 6=6、open 0→1、vague 10→12），open_ended 绝对 S2 仅 3/10，无实质。1B：off/on S4 **9 vs 8**、S2 12 vs 12；agriculture 4→3、finance 2→1（含 1 错上下文/编造）、nutrition 3=3、technology 0→1。
- 机制静默 **18**（1A 11 + 1B 7）：no_financial 5、open_ended 4、no_year 2、technology DM107 F1/F2/F3 ×2 状态 6；SV203 F1 4 跑 3 静默。诚实未命中 0；parametric_leak 0。
- 声明账本 **两阶段零产出**：32 跑 0 条事实级/方面级声明；缺失方面 78，方面声明覆盖率 0；fallback 报告只有总括句。报告 98 的声明指标（0.635/1.0）因"无小节退回全文"缺陷作废。
- 判定：Phase 1 只出诊断、不判产品通过、不扩全量、不打 tag。下一步需用户裁决：①写"覆盖检查 60s 适配"产品预注册；②写 Phase 2 预注册（答案覆盖 + 方面级声明 + 证据支持），首批探针 SV203 F1、DM107 F1/F2/F3。Phase 2 未启动。
- 产物：报告 `量化评测/99-plan67-Phase1复跑-2026-12-04.md`；数据 `outputs/wm_eval_shapes_v2/work/{p67a_r2,computed_p67a_r2}`、`outputs/wm_eval_domains/work/{p67b_r2,computed_p67b_r2}`；批跑 `p135_a`、审计 `p135_b`、判分器 `p134_a`。
