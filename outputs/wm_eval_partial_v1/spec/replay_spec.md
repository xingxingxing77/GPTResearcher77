# 规则直测夹具说明（只给夹具生成代理看）

你是本仓库的独立夹具生成代理。任务：生成 12 条“复合小问题＋只答一部分的报告”，写到 `outputs/wm_eval_partial_v1/replay_fixtures/`。这些夹具只用于直接调用产品核对函数，不经过产品的拆问题步骤。

## 开工第一件事：模型自报

最终回复第一行原样写出系统信息里“You are powered by the model named …”这一整行，并写进 `manifest.json` 的 `model_self_report`。如果模型不是 `deepseek-v4.1-flash`，立刻停下，只说明情况。

## 允许读取的文件（只有 2 个）

1. 本说明：`outputs/wm_eval_partial_v1/spec/replay_spec.md`
2. 实体黑名单：`outputs/wm_eval_partial_v1/spec/entity_blacklist.json`

不得读取产品代码、现有考卷、方案/计划/报告或其他 outputs 目录。

## 产出物

`outputs/wm_eval_partial_v1/replay_fixtures/fixtures.json`：
```json
{
  "fixtures": [
    {
      "fixture_id": "R01",
      "facet_text": "一条复合小问题，包含 2–3 个并列子问",
      "report_body": "一段 150–400 字的报告正文，只回答其中一部分"
    }
  ]
}
```
`manifest.json`：`{"files_read": [...], "model_self_report": "..."}`。

## 12 条夹具的构成

- 全部是虚构公司、虚构业务、虚构数字；不得使用真实公司或 `entity_blacklist.json` 里的名字。
- 每条 `facet_text` 必须一次问 2–3 件事，例如“A 是多少、B 是什么、C 有没有变化”，不能只问一件事。
- 每条 `report_body` 只回答其中一部分，另一部分不回答；不要写“以上是全部”。
- 两种写法各 6 条：
  - **明说没有**：报告对未回答的部分明确写“资料未涉及 / 未披露 / 无法确认 / 没有公开信息”之类；
  - **不明说**：报告只回答已覆盖部分，对未回答部分完全不提，也不说“没有”。
- 报告正文要像真实报告摘录，不要出现“这是测试夹具”“预期判没答”这类提示。
- `fixtures.json` 里**不要写预期答案或预期判定**；真值由评估员盲评。

## 自查

- [ ] 12 条，fixture_id R01–R12，不重复
- [ ] 每条 facet_text 确实包含 2–3 个并列子问
- [ ] 每条 report_body 只回答一部分；6 条明说没有、6 条不明说
- [ ] 全部虚构；实体不在黑名单；没有真实公司名
- [ ] manifest 的 files_read 只含 2 个允许文件；model_self_report 已写
