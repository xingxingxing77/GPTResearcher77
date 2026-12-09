# 复合小问题部分回答被误判为没答：根因报告

日期：2026-12-09
仓库：`E:\GPT Researcher`
分支与版本：`dev`，当前提交 `7caf37ffe127`
调查范围：只读检查计划拆分、答案覆盖提示词、结果解析、方面账本和声明输出

本文把“方面”写成“把用户的大问题拆成的一条小问题”；把“规则直测”写成“绕过产品拆题步骤，直接把复合问题交给核对函数”。第一次出现的评估员，指的是独立判断报告有没有回答问题的评估模型。

## 0. 结论

根因不是模型超时、JSON 解析失败，也不是后面的结果合并把部分答案弄丢了。

真正的根因有两层：

1. 答案覆盖检查对每个“方面”只接收一个 `answered` 布尔值，没有“部分回答”这一层表示。一个方面里只要模型把某一部分判成没有，整条方面就会被压成 `missing`。
2. 提示词第 5 条把“报告明确说某信息没有”直接定义为该方面未回答。这个规则面对单件事时是对的；面对一条包含几件事、报告只缺其中一件的复合方面时，会把另外几件已经回答的内容一起覆盖掉。

整条产品流程没有在这批题上集中暴露问题，是因为它在前面已经用计划提示词要求“每个方面只问一件事”，把复合问题拆成了多条原子方面。报告 107 的规则直测故意绕过这一步，把整条复合问题作为一个方面直接送进核对函数，所以出现了 12 条全部 `missing`、而两位评估员都判“已答”的差异。

本次未改产品代码、未改测试、未改配置、未改提示词、未改记忆库、未改旧卷。只新增本报告。

## 1. 两个入口吃的输入

### 1.1 整条产品流程：先拆成单条方面

计划阶段提示词在 `gpt_researcher/stages/researcher.py:119-131`，其中关键约束在 `gpt_researcher/stages/researcher.py:120`：

- 把原任务拆成“最小必需方面”；
- 每个方面只问一件事；
- 原始任务里有并列的多件事，就拆成多条方面。

计划结果由 `_check_plan_coverage` 解析并保存：

- 调用与解析入口：`gpt_researcher/stages/researcher.py:502-562`
- 写回方面账本：`gpt_researcher/stages/researcher.py:867-880`

报告生成后，`_check_answer_coverage` 从账本读取方面，并把方面文字逐条交给核对函数：

- 读取 `ctx.state.facets`：`gpt_researcher/stages/writer.py:551-552`
- 传入 `[f.text for f in facets]`：`gpt_researcher/stages/writer.py:575-577`

例如报告 107 第二遍的 `P76B_PA08_on`，原问题有三个待答点，产品账本里实际是三条单条方面：

1. 沧汀文旅旗下景区的二次消费占比是多少？
2. 沧汀文旅旗下景区的最大承载量是多少？
3. 沧汀文旅 2025 年接待游客多少人次？

证据：

- `outputs/plan76/acceptance/mapping_p76b/mapping_pkg_part02.json` 的 `M08`
- `outputs/wm_eval_partial_v1/work/p76a_pass2/P76B_PA08_on/meta.json`

这个单元最后是一条方面 `answered`、两条方面 `missing`，没有再被合并成“整题没答”。

### 1.2 规则直测：整条复合问题被当成一个方面

规则直测脚本是 `outputs/memory_eval_v4/scripts/p146_d_plan76_replay.py`。

它从夹具读取 `facet_text`，然后直接传入一个只含一项的方面列表：

- 读取夹具：第 45-46 行
- 直接调用产品核对函数：第 55-56 行
- 方面列表实际是 `[f['facet_text']]`，没有经过计划拆分

因此模型收到的实际输入结构是：

```text
原始任务：用户问题
方面清单：
0. 一条同时问了三个信息点的复合问题
报告正文：只回答其中一部分的报告
```

拼接这段输入的代码在 `gpt_researcher/stages/writer.py:134-139`。

报告 107 的 12 条直测夹具保存在：

- `outputs/wm_eval_partial_v1/replay_fixtures/fixtures.json`
- 结果：`outputs/plan76/replay/replay_results.json`
- 对表：`outputs/plan76/replay/replay_acceptance.json`

## 2. `missing` 的准确触发条件

核对模型先按提示词返回每个方面的一行 JSON，解析代码在 `gpt_researcher/stages/writer.py:145-177`。

一行结果只保留三样东西：

- `answered`：整个方面是否已回答；
- `quote`：报告里的原句；
- `basis`：依据类型。

状态转换在 `gpt_researcher/stages/writer.py:210-227`。

代码会返回 `missing` 的条件只有两个：

| 模型返回 | 代码处理 | 返回状态 |
|---|---|---|
| `answered=false` | `gpt_researcher/stages/writer.py:220-221` 直接记为没答 | `missing` |
| `answered=true`，但 `basis` 是 `absence` 或 `hedge` | `gpt_researcher/stages/writer.py:222-223` 覆盖成没答 | `missing` |

其他分支不是 `missing`：

| 模型返回 | 代码处理 | 返回状态 |
|---|---|---|
| `answered=true`，原句能在报告里逐字找到 | `gpt_researcher/stages/writer.py:224-225` | `answered` |
| `answered=true`，但原句为空、改写或找不到 | `gpt_researcher/stages/writer.py:226-227` | `unknown` |
| JSON、条数或编号不合法 | `gpt_researcher/stages/writer.py:210-213` | 整次核对作废，不是逐方面 `missing` |

报告 107 的 12 次直测结果都有具体状态，且 `error` 为空。因此这 12 条不是超时、空响应或解析失败，而是核对正常完成后主动判成了 `missing`。

### 2.1 提示词为什么会推动模型给出上述结果

核对提示词在 `gpt_researcher/stages/writer.py:44-62`。

与本问题直接相关的规则是：

- `gpt_researcher/stages/writer.py:47`：报告正文里要有针对“该方面”的具体陈述，才算已回答；
- `gpt_researcher/stages/writer.py:48`：不要评价回答全不全；
- `gpt_researcher/stages/writer.py:51`：报告明确说“没有该信息 / 资料未提供 / 无法确认”时，算未回答；
- `gpt_researcher/stages/writer.py:54-58`：定义 `direct`、`absence`、`hedge`、`existence` 四种依据。

矛盾点是：第 48 行说不要评价全不全，但第 51 行是在“整个方面”上执行否认规则。复合方面里出现一个缺失部分时，模型不需要判断整条方面全不全，也会依据第 51 行把整条方面标成 `absence`；代码随后在 `gpt_researcher/stages/writer.py:222-223` 把它写成 `missing`。

## 3. 部分回答是在哪一步丢的

没有任何一步先保存“部分一已答、部分二未答”，然后错误合并。部分信息是在形成单个方面结论时就被压扁了。

完整链路如下：

1. 直测把整条复合问题放进一个方面，绕过了计划拆分。
2. 提示词要求模型对“整个方面”返回一个 `answered`。
3. 报告里的一部分有答案、另一部分明确没有或没有出现时，模型只能把整条方面压成一个结论。
4. 如果模型给 `answered=false`，代码在 `gpt_researcher/stages/writer.py:220-221` 记 `missing`。
5. 如果模型给 `basis=absence`，代码在 `gpt_researcher/stages/writer.py:222-223` 同样记 `missing`。
6. `record_facet_answers` 只是把这个状态原样写入方面账本，没有重新解释：
   - `gpt_researcher/stages/writer.py:588-598`
   - `gpt_researcher/context/research_context.py:324-349`
7. 声明输出再按 `answer_status == "missing"` 列出整条方面：
   - `gpt_researcher/context/research_context.py:429-436`
   - `gpt_researcher/context/research_context.py:439-482`

所以“已经回答的一部分”丢在**面向模型的单布尔结果契约**里，并由提示词第 5 条和代码 `222-223` 行触发。解析器、原句校验和声明输出前的逐条判断都没有机会保留部分回答，因为上游根本没有给它们部分回答的结构。

## 4. 现有数据能证明到什么程度

### 4.1 规则直测结果

`outputs/plan76/replay/replay_acceptance.json` 明确记录：

- 夹具数：12；
- 核对函数状态：12 条全部 `missing`；
- 两位评估员判定的标准答案（下称“真值”）：12 条全部已答；
- 声明准确率：`0/12 = 0.0`；
- 12 条调用错误：0。

其中 6 条报告明确写了某一部分没有或无法确认，另外 6 条没有明确写“没有”，但实际缺一个待答点。这个分布与 `outputs/wm_eval_partial_v1/replay_fixtures/fixtures.json` 一致。

### 4.2 旧数据对 `basis=absence` 的直接证据

旧 24 个单元重新运行后的结果 `outputs/plan73/a1_replay.json` 中，真值为已答却记成没答的有 10 行。逐行读取 `meta.bases` 后，这 10 行全部是 `absence`。

`outputs/plan73/a1_summary.json` 也记录了：

- `answered -> missing`：10 条；
- 说明是“多问句方面里报告明确说某一部分没给”。

这直接证明第 51 行提示词规则与第 222-223 行代码组合会把一个缺失部分扩散成整条方面没答。

报告 107 的直测结果文件只保存了最终 `status`、`quote` 和耗时，没有保存每条模型的 `basis`。因此更严格的表述是：

- 对 6 条明确缺失夹具，`absence` 路径有完整代码和历史数据支持；
- 对另外 6 条隐含缺失夹具，现有结果能证明最终正常返回 `missing`，但不能从已保存结果逐条证明模型内部一定标了 `absence`；
- 两类共同暴露的结构性问题是：复合方面只有一个布尔结果，无法表达部分回答。

## 5. 为什么整条流程通过而规则直测是 0/12

整条流程与规则直测面对的不是同一种方面粒度。

整条流程：

1. 计划提示词要求每个方面只问一件事 `gpt_researcher/stages/researcher.py:120`；
2. 原子方面写入账本 `gpt_researcher/stages/researcher.py:867-880`；
3. 核对函数逐条读取原子方面 `gpt_researcher/stages/writer.py:551-577`；
4. 同一题里已经答的方面记 `answered`，没答的方面记 `missing`；
5. 声明只列真正没答的那几条，不会把整道复合问题写成没答。

规则直测：

1. 不经过计划提示词；
2. 直接把整道复合问题作为一个方面；
3. 模型必须对多个待答点给出一个结论；
4. 一个点缺失就可能触发整条 `missing`。

因此，报告 107 的整条流程通过，不等于核对规则本身能处理复合方面。它是“计划拆分掩盖了核对规则边界”，而不是“核对规则已经稳健处理复合问题”。

现有单元测试也印证了这个覆盖缺口。`tests/memory/test_working_memory_answer_coverage.py:588-594` 名为“部分回答仍算已答”，但测试中的假模型直接返回 `answered=true`，只验证了后半段状态映射，没有验证真实提示词会让模型如何判断一条复合方面。

## 6. 候选通用修法

### 6.1 首选：把答案结果从单布尔升级为三态，并保留原句依据

只改答案核对路径：

- 提示词：`gpt_researcher/stages/writer.py:44-62`
- 解析：`gpt_researcher/stages/writer.py:145-177`
- 状态转换：`gpt_researcher/stages/writer.py:210-227`

模型对每个方面返回：

```json
{
  "facet_index": 0,
  "coverage": "full|partial|none",
  "basis": "direct|absence|hedge|existence",
  "quote": "报告原句"
}
```

其中 `coverage` 的白话含义：

- `full`：方面里的待答点都得到回答；
- `partial`：至少一个待答点有具体回答，但不是全部都有；
- `none`：没有任何待答点得到具体回答。

产品对外仍只写现有的 `answered / missing / unknown`，避免扩大下游改动：

- `full` 或 `partial`，且原句逐字可验证：`answered`；
- `none`：`missing`；
- `coverage` 不合法或声称已答但原句验证失败：`unknown`；
- JSON 整体不合法：维持整次 `fallback`。

提示词要加一条与实体、年份、指标和题型无关的通用规则：

> 如果一个方面包含多个待答点，先逐个看待答点是否在报告中有具体回答。只要至少一个待答点有具体回答，整个方面按“已回答”处理，`coverage=partial`，并使用该具体回答的原句作为依据；只有所有待答点都没有具体回答时，才判未回答。某个待答点明确没有资料，不得覆盖另一个待答点已经给出的具体回答。

同时保留现有的单点保护：

- 单个方面明确说“没有该信息”仍是 `missing`；
- “有没有 / 是否披露 / 是否存在”这类问题回答“没有”仍按存在性回答处理；
- 只有“可能 / 也许 / 尚待观察”仍是 `missing`；
- 所有待答点都缺失时不能因为“部分”机制而翻成已答。

这条改法直接修正规则入口自身，因此换掉全部题目后仍成立。它处理的是“复合方面怎样聚合多个待答点”，不依赖任何具体题面字词，也没有用标点正则猜题目结构。

### 6.2 为什么不能只改计划拆分

计划提示词已经要求原子化，整条流程也是靠它通过。但规则直测的验收明确要求直接调用产品核对入口、不经过外层临时拆分。

此外，计划失败时的备用拆分函数 `_fallback_facets` 只按问号和分号拆分：

- `gpt_researcher/stages/researcher.py:185-198`

逗号连接的并列事项仍可能留成一条复合方面。因此只继续强化计划拆分，既不能通过规则直测，也不能覆盖计划失败后的备用拆分路径。

### 6.3 候选修法的边界

- 如果产品规则改成“必须答全才算答”，不能在 `partial` 时记已答，需要另外写死验收标准。
- 如果报告没有任何具体陈述，只有否认或推测，仍应为 `missing`。
- 如果报告声称有答案，但拿不出逐字原句，仍应为 `unknown`，不能因为增加 `partial` 就跳过原句校验。
- 如果多个待答点之间的依赖关系本身有歧义，模型仍可能拆错；这类情况应落 `unknown` 或进入后续复核，不能用实体词表补规则。
- 本修法只处理答案核对与声明状态，不涉及 RAG、检索架构、记忆库或旧题参数。

## 7. 最小验证记录

本次只运行了与计划拆分和答案核对直接相关的现有单元测试：

```powershell
$env:NO_PROXY='localhost,127.0.0.1,::1'
& 'E:\GPT Researcher\.venv\Scripts\python.exe' -m pytest `
  'tests\memory\test_working_memory_answer_coverage.py' `
  'tests\memory\test_working_memory_plan_coverage.py' -q
```

结果：

```text
60 passed, 1 warning in 1.95s
```

报告 107 已有的 12 条规则直测和两位评估员结果不需要重新调用模型即可复核：

- `outputs/wm_eval_partial_v1/replay_fixtures/fixtures.json`
- `outputs/plan76/replay/replay_results.json`
- `outputs/plan76/replay/replay_acceptance.json`

## 8. 变更声明

未改产品代码。

未改测试、配置、提示词、记忆库、旧题目、参考答案或任务栏。

本次新增文件只有：

- `outputs/plan77/root_cause.md`
