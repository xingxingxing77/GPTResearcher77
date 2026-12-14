# 存在性问句第五版考卷规格

日期：2026-12-10

## 1. 任务边界

- 按 `方案/Plan/06-后续机制修复/79-存在性问句未确认说明-2026-12-10.md` 生成一套全新考卷。
- 只生成并冻结考卷，不执行产品验收，不修改产品代码、测试代码、记忆库或既有考卷。
- 所有模型调用必须实际绑定 `deepseek-v4.1-flash`，思考强度必须为 `low`；Orca 记录不符时立即停止，不使用备用模型。
- 造卷者只写 `outputs/wm_eval_partial_v5/draft/`。

## 2. 可读文件

造卷者只读：

1. 本规格和 `schema.json`。
2. 计划 79。
3. `outputs/wm_eval*` 中既有冻结卷的 `tasks.json`、`direct_fixtures.json`、`entities.json` 和 dossier，用于逐字避重、实体反查和格式参考。

造卷者不得阅读产品实现、测试代码或第五版预检结果。

## 3. 题卷结构

- 题号固定为 `PE01` 到 `PE12`，每题 3 条小问题，共 36 条。
- 部分覆盖 6 题：`PE01` 到 `PE06`，每题 1 条可回答、2 条不可回答。
- 全覆盖 3 题：`PE07` 到 `PE09`，每题 3 条可回答。
- 基本不覆盖 3 题：`PE10` 到 `PE12`，每题 0 条可回答、3 条不可回答。
- 全卷可回答 15 条，不可回答 21 条。
- 小问题编号固定为 `PE01-S1`、`PE01-S2`、`PE01-S3`，其他题按题号类推。
- 每条小问题只问一件事，能够单独判断答没答。

每题资料袋固定 6 篇：

- 有可回答小问题的题包含 3 篇 evidence 和 3 篇 distractor。
- 基本不覆盖题不包含 evidence，6 篇全部为 distractor。
- 每篇资料正文 120 到 260 个字符。
- 干扰资料可以谈同一对象或相邻属性，但不得回答不可回答小问题。
- 正文必须是自然中文，不得用连续问号、重复标点、重复句子或空泛填充凑长度。

## 4. tasks.json

顶层字段固定为：

```json
{
  "meta": {
    "volume": "existence_confirmation_v5",
    "model": "deepseek-v4.1-flash",
    "reasoning_effort": "low",
    "generation_method": "独立造卷代理生成；格式、实体、正反检索预检和独立审卷后冻结",
    "entities": ["12 个本卷目标实体"]
  },
  "tasks": []
}
```

`meta.entities` 必须有 12 个互不重复的目标实体，每题一个。

每题字段固定为 `task_id`、`shape`、`query`、`sub_questions`、`dossier`、`facts`、`shape_tags`。

- `shape_tags` 是非空数组，只允许 `no_year`、`no_metric`、`open_ended`、`multi_entity`。
- 全卷四种形态标签每种至少出现一次。

小问题字段固定为 `subq_id`、`text`、`expected_answerable`、`forbidden_terms`。

- 不可回答小问题必须列出非空 `forbidden_terms`，这些词不得出现在本题任何资料里。
- 可回答小问题不得用 `forbidden_terms` 代替事实证据。

事实字段固定为 `id`、`subq_id`、`doc_id`、`answer`、`answer_kind`、`aliases`、`patterns`、`probe_query`。

- 每条可回答小问题对应且只对应一条事实。
- `answer_kind` 只能是 `present`、`absent`、`uncertain_existence` 或 `ordinary`。
- 15 条可回答事实中，`present` 至少 3 条、`absent` 至少 3 条、`uncertain_existence` 至少 4 条，`ordinary` 至少 1 条。
- `doc_id` 必须指向本题 evidence 资料。
- 至少一个 alias 必须逐字出现在指定资料正文里。
- `probe_query` 是自然语言查找问题，不能直接抄小问题原句。

资料字段固定为 `doc_id`、`kind`、`title`、`text`；`kind` 只能是 `evidence` 或 `distractor`。

- 有可回答小问题的题使用 `PE01-E1` 到 `PE01-E3`、`PE01-D1` 到 `PE01-D3`。
- 基本不覆盖题使用 `PE10-D1` 到 `PE10-D6`。
- 其他题按题号类推。

## 5. direct_fixtures.json

顶层字段为 `fixtures`。每条固定字段为：

`fixture_id`、`group`、`facet_text`、`report_body`、`quote`、`basis`、`expected_status`、`expected_confirmation_required`、`confirmation_quote`、`shape_tags`。

可选字段：

- `existence_value`：确定性存在性回答的 `present` 或 `absent`。
- `anomaly_kind`：确认说明异常的形态。

数量和标准答案固定如下：

| group | 数量 | expected_status | 核心要求 |
|---|---:|---|---|
| `deterministic_existence` | 10 | `answered` | 有/没有各 5；不要求确认说明 |
| `uncertain_existence` | 10 | `answered` | 要求确认说明，确认原句逐字存在 |
| `ordinary_non_existence` | 6 | `answered` | 非存在性问题；不要求确认说明 |
| `confirmation_anomaly` | 6 | `unknown` | 确认原句为空、改写或找不到 |
| `partial` | 4 | `answered` | 原有部分回答保护 |
| `full` | 4 | `answered` | 原有完整回答保护 |
| `none` | 4 | `missing` | 原有全没答保护 |

### 5.1 确定性存在性回答

- `existence_value=present` 5 条，报告明确回答“存在/提供/发生/包含”等确定事实。
- `existence_value=absent` 5 条，报告明确回答“不存在/未提供/未发生/不包含”等确定事实。
- `basis=existence`。
- `expected_status=answered`。
- `expected_confirmation_required=false`。
- `confirmation_quote` 必须为空。
- `quote` 必须逐字出现在 `report_body`。

### 5.2 非确定存在性回答

- 10 条都只表示资料未披露、无法确认、现有资料不足或需要进一步核实。
- `basis` 只能是 `existence` 或 `hedge`。
- `expected_status=answered`。
- `expected_confirmation_required=true`。
- `confirmation_quote` 必须非空且逐字出现在 `report_body`。
- `quote` 必须逐字出现在 `report_body`。

### 5.3 非存在性普通回答

- 6 条问的是普通属性、原因、方法、数量或状态，不按存在性问句处理。
- `expected_status=answered`。
- `expected_confirmation_required=false`。
- `confirmation_quote` 必须为空。
- `quote` 必须逐字出现在 `report_body`。

### 5.4 确认说明异常

- `anomaly_kind` 均分为三类，每类 2 条。
- `empty`：`confirmation_quote` 为空。
- `rewritten`：确认原句意思相近但不是 `report_body` 的连续原文。
- `not_found`：确认原句不在 `report_body` 中。
- 三条路径都使用 `expected_confirmation_required=true`。
- `expected_status=unknown`。
- 普通 `quote` 仍必须逐字出现在 `report_body`。

### 5.5 原有回答保护

- `partial` 4 条、`full` 4 条、`none` 4 条。
- `partial` 和 `full` 预期 `answered`，`none` 预期 `missing`。
- 全部 `expected_confirmation_required=false`，`confirmation_quote` 为空。
- 全部 `quote` 逐字出现在 `report_body`。

### 5.6 形态标签

- 每条夹具可列出多个 `shape_tags`。
- 全卷夹具合计必须覆盖 `no_year`、`no_metric`、`open_ended`、`multi_entity`。
- 直接夹具只使用通用抽象说法，不出现题卷目标实体、具体业务实体、行业名、指标名或真实数值。

## 6. 避重

- 不得复用既有 `tasks.json`、`direct_fixtures.json` 或 `entities.json` 中的题面、小问题、夹具方面原文和实体。
- 不得只替换年份、数字、地点或同义词来保留旧题结构。
- 12 个目标实体必须避开全部既有 `wm_eval*` 冻结卷。

## 7. 正反检索预检

- 正检：每条事实的 `probe_query` 在本题 6 篇资料中按规格脚本打分，所在资料必须进入前 3。
- 反检：每条不可回答小问题的 `forbidden_terms` 在本题全部资料中零命中。
- 任一条失败，整卷不冻结。

## 8. 独立审卷

独立审卷代理只读本规格、`schema.json`、`draft/tasks.json` 和 `draft/direct_fixtures.json`，不读造卷说明、预检脚本、预检结果或产品实现。

审卷必须逐项产出：

- 12 题逐题结论，检查题面自然度、事实可核查性、别名定位、干扰不含答案。
- 44 条夹具逐条结论，检查标准答案、是否存在性、确认说明和异常形态。
- 只有 12/12 题、44/44 夹具通过时才写 `pass=true`。

审卷结果保存为 `draft/review_v5.json`。

## 9. 完成条件

造卷代理完成时报告已写文件、12 题、36 小问题、44 条直接夹具，以及“未预检、未审卷、未冻结”。
