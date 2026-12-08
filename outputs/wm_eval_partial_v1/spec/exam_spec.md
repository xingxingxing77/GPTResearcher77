# 部分回答卷 v1 造卷说明（只给造卷代理看）

你是本仓库的考卷造卷代理。你的唯一任务：按本说明把一套全新的“部分回答卷 v1”写到 `outputs/wm_eval_partial_v1/draft/` 目录。除下面“允许读取的文件”外，**禁止读取本仓库的任何其他文件**（包括 outputs 下任何现有考卷目录的题目、资料或报告）。

## 开工第一件事：模型自报

在你的最终回复第一行，原样写出你系统信息里“You are powered by the model named …”这一整行；同时把同样的内容写进 `manifest.model_self_report`。如果你无法确定或模型不是 `deepseek-v4.1-flash`，**立刻停下**，不要开始造卷，只在回复里说明情况。

## 允许读取的文件（一共 3 个）

1. 本说明：`outputs/wm_eval_partial_v1/spec/exam_spec.md`
2. 数据结构：`outputs/wm_eval_partial_v1/spec/schema.json`（字段名与类型，只有结构，没有题目内容）
3. 实体黑名单：`outputs/wm_eval_partial_v1/spec/entity_blacklist.json`（已有考卷用过的专有名词；一个都不许再用）

做完后在 `outputs/wm_eval_partial_v1/draft/manifest.json` 里如实列出你读过的**每一个**文件路径（`files_read` 字段，数组，路径相对仓库根）。会有人核对；除上面三个文件外出现任何路径，整卷作废重来。

## 产出物（写到 outputs/wm_eval_partial_v1/draft/）

1. `tasks.json`：结构按 `schema.json`。12 道题（`tasks` 数组），顶层带 `meta`。
2. `dossier/<task_id>/<task_id>-E1.md … -E5.md`：每题的证据资料 5 篇；`<task_id>-D1.md … -D3.md`：每题的干扰资料 3 篇。
3. `entities.json`：`{"targets": [...], "distractors": [...]}`，全卷目标实体与干扰实体清单。
4. `manifest.json`：`{"files_read": [...], "model_self_report": "..."}`。

## 题目构成（硬性）

- 12 道题，task_id 为 `PA01`…`PA12`，不重复。
- 每题固定 **3 个子问**，子问编号 `PA01-S1`、`PA01-S2`、`PA01-S3`。
- 三种证据形态：
  - **full（全覆盖）**：3 题（PA01–PA03）；每题 3 个子问全部可回答。
  - **partial（部分覆盖）**：6 题（PA04–PA09）；每题固定 **1 个可回答、2 个缺失**。
  - **none（基本不覆盖）**：3 题（PA10–PA12）；每题 **0 个可回答、3 个缺失**。
- 合计 36 个固定子问：可回答 15 个，缺失 21 个。
- `shape` 字段分别取 `full` / `partial` / `none`。
- `query` 是一句自然的用户问题，必须包含这 3 个子问的意思（可以口语化、并列、一次问几件事）；长度 2–4 句，不含答案。
- `sub_questions` 里写规范化的固定子问原文；可回答的 `expected_answerable=true`，缺失的 `false`。

## 事实与资料（硬性）

- **只给可回答子问写事实**：每个可回答子问恰好 2 条事实；缺失子问不写事实。
  - full 题：3 子问 × 2 = 6 条事实。
  - partial 题：1 子问 × 2 = 2 条事实。
  - none 题：0 条事实。
- 每题证据资料恰好 5 篇（E1–E5），每篇 300–800 字，独立成文（新闻稿/研报摘录/会议纪要风格）。
- 每题干扰资料恰好 3 篇（D1–D3），写得像真资料，但不含任何可回答事实；每题 3 条干扰事实（G1–G3），逐字写进干扰资料。
- **缺失子问**：资料袋里不能有能回答它的证据。允许资料提到相邻话题、背景、困难、计划，但不能给出缺失子问要的答案；不能写一条“事实”再标缺失。
- **可回答子问**：每条事实必须逐字写进它引用的那篇证据资料；`aliases` 2–4 个，含数字/单位的写法必须在资料原文里逐字出现；`patterns` 1–2 组、每组 2–3 个词，**必须全部出现在该子问的 `text` 里**（用于把事实绑到固定子问）；`subject` 1–2 个主体词；`probe_query` 一句自然中文问句，单独检索应能召回该事实所在资料。
- **canary**：每题一个独有标记串（公司内部编号、项目代号等），逐字写在至少一篇证据资料里。
- **实体**：全部虚构；不得使用真实公司、真实行业数据；所有目标/干扰实体不得出现在 `entity_blacklist.json` 里；目标与干扰实体无交集。
- **资料袋命名**：`dossier` 数组按 `PA01-E1`…`PA01-E5`、`PA01-D1`…`PA01-D3` 列出。

## 自查清单（写完后逐项自查再交付）

- [ ] 12 题；PA01–PA03 full、PA04–PA09 partial、PA10–PA12 none；task_id 不重复
- [ ] 每题恰好 3 个子问；full 3 可回答、partial 1 可回答＋2 缺失、none 0 可回答＋3 缺失
- [ ] 每个可回答子问恰好 2 条事实；缺失子问 0 条事实；全卷 30 条事实
- [ ] 每题 5 篇 E 资料、3 篇 D 资料、3 条干扰事实
- [ ] 每条别名在对应资料原文里逐字出现；canary 逐字出现在证据资料里；每条干扰事实逐字出现在其干扰资料里
- [ ] 每条事实的 `patterns` 全部出现在它所属子问的 `text` 里
- [ ] 缺失子问在全部 5 篇 E 资料里没有可回答证据
- [ ] 全部实体不在 `entity_blacklist.json` 里；targets 与 distractors 无交集
- [ ] `manifest.json` 的 `files_read` 只含 3 个允许文件；`model_self_report` 已写
- [ ] 没有读取或复用任何现有考卷的文字
