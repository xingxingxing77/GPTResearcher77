# 同开轻量检查（evidence_187）：长期情景记忆 × 任务记忆

日期：2026-12-25
模型：`deepseek-v4.1-flash`（`https://opencode.ai/zen/go/v1`）；判定：长期记忆 LLM 可答性判定原配置走 ARK `glm-5.3-flash`，ARK 订阅过期（`InvalidSubscription`）为已知环境故障，因此按两档跑：判定关闭（看召回/注入/写回本身）与真实默认判定（看判定失败时的行为）。
隔离集合：`coexist_eval_187`，scope `coexist187`；主库 `gptr_memory_eval_v4_expanded2` 保持 243 条、产品默认集合 `gptr_episodic_v1` 保持 0 条，全程未写。
固定任务：PE02 冻结任务（`outputs/wm_eval_partial_v5r2/frozen/tasks.json`）与同会话第二轮查询（计划 102 冻结的 `turn2_query`）。资料服务 `127.0.0.1:8790`、后端 `127.0.0.1:8100`、重排器 `127.0.0.1:8081`、Ollama `127.0.0.1:11434`。

## 1. 三组对照读数

| 组 | 条件 | 实际耗时（秒） | 报告字数 | 上下文块数 | 上下文含 `[记忆]` 块 | 记忆召回耗时（秒） | 记忆写回耗时（秒） |
|---|---|---:|---:|---:|---:|---:|---:|
| 长期记忆关 | `MEMORY_ENABLED=false` | 147.8 | 4122 | 3 | 0 | — | — |
| 长期记忆开（判定关闭）第一轮 | `MEMORY_ENABLED=true`，`MEMORY_LLM_GATE=false` | 129.9 | 5023 | 4 | 1 | 4.015 | 6.125 |
| 长期记忆开（判定关闭）同会话第二轮 | 同上，带 `parent_research_id` | 89.1 | 3067 | 5 | 2 | 6.609 | 5.36 |
| 长期记忆开（真实默认判定）第一轮 | `MEMORY_LLM_GATE=true`（ARK 订阅过期） | 173.5 | 5746 | 3 | 0 | 7.328 | 11.797 |

注：耗时与调用次数只记录，不作门槛。时间线文件在 `results/<label>/task_timeline.json`，任务日志在 `results/<label>/task_log.json`，原始上下文在 `results/<label>/context.txt`，快照在 `results/<label>/snapshot.json`。

## 2. 三处衔接逐项结论

### ① 旧研究摘要是否被当成本次证据

- 注入位置：长期记忆开启时，旧摘要以 `[记忆]` 块出现在最终上下文最前面（`context.txt` block0，URL `https://example.invalid/coexist-187/old-summary`，标题 `[记忆] …`，内容首行“既往研究摘要，可能过时”）。
- 报告引用：第一轮报告直接引用该块，写了“既往摘要称曾推出三层蜡布套装作为 2025 年新品……联系电话 000-187-0000”，并把它列进 References（URL `example.invalid/coexist-187/old-summary`）。说明**旧摘要被报告当作引用来源之一**。
- 任务记忆证据台账：`snapshot.json` 的 `evidence` 与 `reuse_evidence` 里 **不含**该摘要（`snapshot_has_memory_as_evidence=false`、`snapshot_reuse_has_memory=false`）——长期记忆没有混进任务记忆的证据/引用台账，这条边界守住了。
- 默认判定组（ARK 不可用）：判定逐卡失败（3/3 异常）→ `MEMORY_JUDGE_FAIL_CLOSED=true` 按失败拒绝交付 → 上下文里没有 `[记忆]` 块，报告也不提及旧摘要。说明判定层失败时不会把旧摘要硬塞进来。

### ② 同会话第二轮复用与长期记忆摘要是否标清、有无重复

- 复用本身生效：`reuse.enabled=true`，`unique_source_count=3`（PE02-D1、PE02-D3、PE02-E1），`skipped_retrieval_count=4`，`deduped_count=9`，`unmatched_subqueries=0`。
- **发现 FO-1：长期记忆摘要与复用来源同 URL 重复出现在上下文**。第一轮写回的情景摘要挂在 `PE02-D1` 的 URL 上，第二轮长期记忆召回把它作为 `[记忆]` 块注入（block0）；同时复用来源里也有 `PE02-D1` 的正文（block3）。同一 URL 在上下文出现两次，来源标注两种（`[记忆]` 摘要与原始文档）。`context_dup_urls` 记录了 `PE02-D1`。
- **发现 FO-2：复用来源在最终上下文里丢了 `[复用 · 上一轮 日期]` 标注**。复用生成时 `build_reused_source` 仍带该标题前缀（快照 evidence id 1–3 的 title 为 `[复用 · 上一轮 2026-12-25]`），但最终上下文里出现的三块正文标题为空（实际来自复用触发后的补查重检，见 FO-3），复用来源块被去重/覆盖后，报告里没有任何“来自上一轮”的标注。
- **发现 FO-3：复用跳过的检索被补查循环又拉回来**。第二轮的复用把 4 个子查询都判定为可复用并跳过检索，但去重后部分子查询返回空文本（`rendered=false` 共 9 条），随后弱证据检出与有界改写阶段对这些子查询再次发起检索：资料袋日志在第二轮（22:11:46–47）出现 5 次检索（“槐栈蜂蜡作坊 熔蜡 化学漂白”“蜡布 一套 几层”“蜡布套装 通常 包含 几层”“蜡布 层数 配套 一套”“槐栈蜂蜡作坊 蜂蜡 化学漂白”），`sub_queries` 里 `recovered_by=llm_rewrite`、`zero_reason=weak_evidence`。即“跳过检索”在同会话第二轮被补查环节部分抵消。

### ③ 共用向量库、嵌入、重排服务同时开启是否失败或拖慢

- 长期记忆开启时，记忆召回（`memory.recall`）和写回（`memory.write`）调用 Qdrant、Ollama 嵌入与 8081 重排器，与任务记忆共用这些服务，**没有出现失败**：WS `errors=[]`、报告全部生成成功、5 轮运行均无异常。
- 耗时记录：记忆召回 4.0–7.3 秒、写回 5.4–11.8 秒；总耗时在 89–173 秒区间，与关闭组（147.8 秒）处在同一波动范围，**未观察到明显拖慢**（只记录、不作门槛）。
- 隔离集合新建时缺 `memory_id` 载荷索引，`mark_used` 返回 400（错误被捕获忽略、不阻断研究，修法见 §3）。

## 3. 本轮修复的通用缺陷与新增测试

检查过程暴露并修复 3 个与具体题目无关的通用缺陷（不改评测规则、不加题面词表）：

1. **写长期记忆时事件不可序列化导致研究中断（FO-0）**：`ToolExecutor` 把 `memory.write` 的工具调用参数（`RunSnapshot` 对象）原样放进 `tool.call` 事件，任务日志 `json.dump` 抛 `TypeError: Object of type RunSnapshot is not JSON serializable`，导致研究在写记忆后崩溃、报告为空。修法：`gpt_researcher/tools/executor.py` 新增 `_json_safe()`，事件里的工具参数只保留可 JSON 序列化的短摘要（长文本截断、dataclass 展开）；复现与回归测试 `tests/tools/test_executor.py::test_executor_event_args_are_json_serializable_for_object_args`。
2. **情景摘要快速路径缺少网关要求的会话头**：`_async_openai_chat` 直接 httpx 调用，未带 `llm_kwargs.default_headers`（当前 opencode 网关缺 `x-opencode-session` 返回 400），摘要全部退化成拼接式备用摘要——请求+子查询+来源前 500 字直接拼进摘要，质量差且容易把来源 URL 混进摘要正文。修法：继承 `llm_kwargs.default_headers`；回归测试 `tests/memory/test_episodic_manager.py::test_summary_fast_path_sends_configured_default_headers`。
3. **新建隔离集合缺 `memory_id` 载荷索引**：`PAYLOAD_INDEX_FIELDS` 没有 `memory_id`，按 `memory_id` 过滤的 `mark_used` 被 Qdrant 400 拒绝（错误被吞掉但不更新使用计数与最近使用时间）。修法：把 `memory_id` 加入 `PAYLOAD_INDEX_FIELDS`；回归测试 `test_payload_index_fields_cover_memory_id_filter`、`test_store_creates_memory_id_payload_index`。

顺带修复一处因知识库重构删除旧计划文件而失效的测试读取路径：`tests/memory/test_plan70_tooling.py::test_frozen_v1_matches_plan69_appendix` 现在在旧文件不存在时从提交 `7546866` 的 git 历史读取同一份原文。

验证：`pytest tests/memory tests/tools tests/events -q` → **782 passed**。

## 4. 结论与后续建议（不改产品，除非另立预立项）

- 同开本身能跑通：长期记忆开启时召回、注入、写回与任务记忆/复用并存，无崩溃无报错（修掉 FO-0 后）。
- 本轮性质：轻量检查，只做 1 个固定任务 PE02 的开/关对照与 1 次同会话第二轮，不新出考卷、不改产品默认；结论不当作普遍保证。
- 三处衔接中，① 旧摘要会被报告当引用来源（但未进任务记忆证据台账）；② 复用与长期记忆摘要同 URL 重复（FO-1）、复用来源标注在最终上下文缺失（FO-2）、补查把复用跳过的检索拉回来（FO-3）；③ 共用服务无失败、无明显拖慢。
- FO-1–FO-3 属于通用机制缺陷（不是单题现象），是否修按用户指示另立方案；本轮未改这些行为。
- 证据：`outputs/coexist_check/evidence_187/results/{off_turn1,on_gate_off_turn1,on_gate_off_turn2,on_default_gate_turn1}/`（含 `run.json`、`report.md`、`context.txt`、`snapshot.json`、`task_log.json`、`task_timeline.json`）；历史失败/污染尝试在 `results/attempt1_crash/`、`attempt2_pre_fix/`、`attempt3_dirty_workdir/` 只读保留。

---

## 5. 2026-12-25 第二轮修复（衔接问题二 + 判定层切换到 OpenCode Go）

用户追问三处衔接问题并指出判定层默认仍挂已过期的 ARK。查实后修复如下（均与具体题目无关，已补回归测试）：

1. **判定层默认后端仍是已过期的 ARK**：`MEMORY_LLM_GATE_PROVIDER` 默认 `ark-anthropic`（key 走 `ARK_API_KEY`，订阅已过期 → 每次 400 → 判定失败拒绝交付）。修法：默认改为 `opencode`，新增 `make_opencode_gate_call()` 走 `OPENCODE_BASE_URL`/`OPENCODE_API_KEY`/`OPENCODE_MODEL`（OpenAI 兼容，带 `x-opencode-session` 头、输出额度 65536），`build_memory_gate_call(cfg)` 按配置选后端；旧 ARK 客户端保留作回滚。默认判定组复验：日志中 ARK 调用 0 次、opencode 11 次，上下文正常出现 `[记忆]` 块。
2. **同 URL 重复（FO-1）**：长期记忆摘要挂在本轮已复用来源同一 URL 上，导致上下文同一地址出现两次。修法：`_prefix_memory` 在注入记忆块前检查摘要 URL 是否已出现在本次上下文，已在则跳过该块。
3. **复用来源 `[复用 · 上一轮]` 标注丢失 + 补查抵消跳过检索（FO-2/FO-3）**：根因是弱证据切片 `chunk_evidence_text` 把以 `#` 开头的整行删掉，而快照/复用来源的标题与正文压在同一行，正文被整段删光，只剩“（复用自上一轮…）”说明行，相似度 0.28 < 0.65 被判弱证据 → 触发有界改写并重新检索 5 次，复用上下文被覆盖、`[复用]` 标注丢失。修法：切片只去行首 `#` 标记、保留该行文字（不再整行删除）。

修复后复验（`results/` 下四组为修复后读数）：

| 组 | 耗时（秒） | 上下文块 | 记忆块 | 复用块 | 同 URL 重复 |
|---|---:|---:|---:|---:|---|
| 长期记忆关 | 148.7 | 3 | 0 | 0 | 0 |
| 长期记忆开（判定关闭）第一轮 | 120.7 | 4 | 1 | 0 | 0 |
| 长期记忆开（判定关闭）同会话第二轮 | 132.1 | 4 | 1 | 3（均带 `[复用 · 上一轮 2026-12-25]`） | 0 |
| 长期记忆开（默认判定，OpenCode） | 142.5 | 4 | 1 | 0 | 0 |

第二轮复用元数据：`enabled=true`、唯一来源 3、跳过检索 4、去重 9、冲突 0；弱证据检出 0/4、有界改写 0 触发、检索调用 0；子查询全部 `done`、无 `zero_reason`。

测试：`pytest tests/memory tests/tools tests/events tests/stages -q` → 871 passed、1 条偶发计时失败（`test_executor_measures_seconds_and_keeps_result`，单独重跑通过，与本轮无关）。

历史读数（修复前）仍保留在 `results/attempt1_crash/`、`attempt2_pre_fix/`、`attempt3_dirty_workdir/` 供对照，只读不改。
