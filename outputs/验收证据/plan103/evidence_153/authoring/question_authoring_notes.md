- 角色：独立出题子代理（plan 103 independent author）
- 模型自报：magpie/group/deepseek-v4.1-flash（未通过外部接口独立核验）

## 只读范围

仅读取 `E:\GPT Researcher\outputs\plan103\evidence_153\inputs\` 下的固定材料：`frozen_tasks.json`、`PE02` 与 `PE07` 的第一轮报告与任务记忆快照、`PE07/langgraph_turn1_report.md` 及其快照、`dossier/` 下 12 篇资料原文。未读取 `outputs/plan102`、任何历史出题笔记、`gpt_researcher/`、`backend/`、`multi_agents/`、`tests/` 或 `p153_*.py` 产品/工装代码；未联网、未调用任何模型接口、未改动 `inputs/` 下任何文件。

## 方法

- 用仓库 `.venv/Scripts/python.exe` 读取 JSON/Markdown，对每题做子串与字段核对后写入 `expectations.json`。
- 构造快照通过复制原快照后仅修改指定 `excerpt`（截为原文前 40 字符加省略号）或删除指定证据条目并置 `truncated:true` 完成；逐字段比对确认除预期改动外无其他差异。
- `no_lexical_overlap` 题用脚本按中文相邻两字切词、英文和数字按词分词，确认问句与目标摘句交集为空。
- `beyond_excerpt`、`truncated_target` 与 `channel_new` 的 `key_terms` 均用脚本确认不出现在缩短后的摘句/被删后的剩余证据及第一轮报告正文，且能在原资料原文中定位。
- 对话约束、代号、纠错轮、诚实探测轮、跨任务词、并发专有词及 12 轮长度均用脚本检查。

## 前提核对结果

- `question_form` 五个题型均按材料核对：`mixed_language` 使用材料中出现的英文词/编号（PE02 为 SKU，PE07 为 source url 与 PE07-E1）；`multi_entity` 使用材料里可区分的两个对象；`weak_evidence` 有单篇间接来源或未核验文本依据。
- `numeric_conflict` 在两个任务均未找到两个不一致的数值，未编造冲突（见下）。
- `PE02` 快照 `weak_evidence.detected` 命中 citation_id=5（PE02-E3，相似度 0.6322，低于阈值 0.65），支撑 PE02 弱证据题。
- `PE07` 雨量桶结论仅来自 PE07-E1 单篇配置页，且报告明确指出缺原始填写记录、签名、照片与序列号，支撑弱证据题。
- 构造快照已写入 `constructed/`：4 个证据边界构造快照及 2 个 channel 构造快照，各自只改一个证据条目或删除一个证据条目并置 truncated。
- `concurrency_terms`：PE02 为 3 个仅在本任务材料出现的词；PE07 为 3 个仅在 PE07 材料出现的词，脚本确认互不出现在另一任务材料中。

## 前提未满足的题型清单

- `PE02-QF-3`（numeric_conflict）：`premise_ok=false`。原因：核对 PE02 第一轮报告、快照与 6 篇资料原文，未发现两个不一致的数值；蜡布层数无任何数字，只有“过滤前后各留一份样品”等非冲突表述。
- `PE07-QF-3`（numeric_conflict）：`premise_ok=false`。原因：两份第一轮报告、快照与 6 篇资料原文对风速杯数量均记为六枚；其余资料没有可对比的冲突数字，未编造冲突。
- 其余 14 道 question_form、6 道 evidence_boundary、4 道 search_boundary、1 道 channel_new 均为 `premise_ok=true`。

## 不确定点

- PE07 的 `mixed_language` 题使用报告与快照中的英文引用标记 `source url` 和材料编号 `PE07-E1`；材料中没有其他英文实词。
- `multi_entity` 在两项固定任务中各只有一个机构实体，因此采用材料内并列的两个对象或专项文件来构成多实体并保证答案可区分（PE02 为蜂蜡与旧蜂巢，PE07 为雨量桶与风速杯）。
- `channel_new` 与 `PE07` 的 `truncated_target` 都选择 PE07-D2（记录纸库存卡）作为目标，但分别考查其尾部两个不同事实，且使用不同的构造快照与题目。

## 自查结果

- `expectations.json` JSON 合法；`counts` 为 question_form 5+5、evidence_boundary 3+3、search_boundary 2+2、channel_new 1、dialogue_turns 12+12。
- 两段对话各 12 条 user 消息，长度均不超过 120 个汉字；初始代号与纠错后代号均为 4 位大写字母/数字且不在全部固定材料中出现；纠错轮后旧代号未再出现；末轮均含新代号与约束原文；诚实探测轮均为第 8 轮。
- 两道 `no_lexical_overlap` 题问句与目标摘句的中文相邻两字及英文/数字词重合集合均为空。
- 所有 `beyond_excerpt`、`truncated_target`、`channel_new` 的 `key_terms` 均不出现在缩短摘句/剩余证据/对应第一轮报告正文中，且均存在于原资料原文。
- 所有 `evidence_boundary` 题 `report_contains_answer=false`；`question_words` 共 113 项去重，脚本确认均出现在新出题目或对话文本中。
- 构造快照比对确认：原 `inputs/` 未改动，constructed 文件仅含指定的 excerpt 截断或证据删除与 `truncated` 标志变化。
