# 第六版考卷独立审卷提示词（计划拆分，plan/81）

日期：2026-12-12

## 0. 你是谁、要做什么

你是一次性的审卷者。任务：逐题检查一份刚造好的中文考卷（14 道题，每题带 6 篇资料的"资料袋"），把结论写进指定地址。这份说明就是你的全部任务，不需要别的上下文。你只挑毛病：不改考卷，不替造卷者补内容。

## 1. 开工第一件事：自报模型

先把你系统信息里这一行原样抄下来（逐字，不改写、不补充）：

    You are powered by the model named …

- 抄下来，写进结果的 `reviewer_model_self_report`。
- 这一行里的模型名不是 `deepseek-v4.1-flash`，或者你拿不到这一行：**照常审卷**，但在 `notes` 里如实写明。不要编造那一行，也不要换模型。

## 2. 产出文件，地址固定

只写一个文件：`E:\GPT Researcher\outputs\wm_eval_split_v6\draft\review_v6.json`，UTF-8（不带 BOM）的 JSON。

只许写这一个文件。不改考卷、产品代码、测试、已有考卷和 `方案\` 里的任何文件；不做 git 提交；不跑任何检查脚本。

`review_v6.json` 的写法：

```json
{
  "reviewer_model_self_report": "You are powered by the model named …（原样抄那一行）",
  "reasoning_effort": "low（你的实际思考强度；不知道就写 unknown）",
  "files_read": ["你读过的每一个文件的完整路径"],
  "pass": true,
  "task_results": [
    {"task_id": "PG01", "pass": true, "problems": []}
  ],
  "notes": "没做到或拿不准的要求；没有就写空字符串"
}
```

- `task_results` 必须 14 条，题号 PG01 到 PG14 按顺序，一条不缺。
- 某道题有下文第 4 节任何一条毛病，这道题 `pass` 写 `false`，并在 `problems` 里逐条写清楚：是哪条小问、哪篇资料、毛病是什么。
- 14 道题全部 `pass`，总的 `pass` 才写 `true`。

## 3. 可以读什么、不可以读什么

可以读的只有这三个文件：

1. `E:\GPT Researcher\outputs\wm_eval_split_v6\spec\exam_spec.md`（造卷说明，考卷的规格）
2. `E:\GPT Researcher\outputs\wm_eval_split_v6\spec\schema.json`（字段清单）
3. `E:\GPT Researcher\outputs\wm_eval_split_v6\draft\tasks.json`（要审的考卷）

不可以读：`gpt_researcher\`、`tests\`、`方案\`、`outputs\plan*`、`outputs\wm_eval_split_v6\scripts\`、`outputs\` 下别的考卷文件夹，以及上面三个以外的任何文件。你读过的每个文件都要写进 `files_read`。

## 4. 每道题逐条查这 8 项

14 道题每一道，下面 8 项都要看：

1. **小问能从题面推出来**：每条标准小问都是这道题的题面（`query`）这句话自然会问到的，不是凭空加进来的；题面和任何一条小问都没有把答案本身写出来。
2. **类型标签对**（字段 `kind`）：`concrete_fact` 只问一个具体的数量、时间、名称、来源、名单或条件；`status` 问的是某项信息有没有被资料说清楚或公开；`comparison` 问的是和另一对象的比较、差异或相同点；`open` 是其余的开放式问题。一条小问同时问了两件具体的事，算毛病。全卷 4 条 `status` 小问的问法互不相同。
3. **每条小问只问一件事**：没有把两个具体信息塞进同一条小问。
4. **事实真在资料里**：每条事实（`facts`）的 `answer`，能在它 `doc_id` 指的那篇资料正文里找到依据；`answer_kind` 标得对——`present` 是资料明确说有、是这样，`absent` 是资料明确说没有、没做或没公布，`uncertain_existence` 是资料说法不确定、要进一步核实，`ordinary` 是普通事实。
5. **能答的小问真的能答**：只看题面和 6 篇资料、不看 `facts`，也能找到那条小问的答案；答案只在 `evidence` 资料里，不在 `distractor` 资料里。
6. **不能答的小问真的不能答**：`expected_answerable` 为 `false` 的小问，把这题 6 篇资料全看完也找不到答案；它的 `forbidden_terms` 里的词在 6 篇资料里一次都没出现。
7. **资料袋像真的**：`distractor` 资料和题目主题有关、看起来有用，但不回答这题的任何一条事实；同一题的资料彼此不矛盾；每篇正文 150–400 个字符。
8. **形状标签对**：`shape`（`full` 全部小问能答、`partial` 部分能答、`none` 全部不能答）和这道题能答小问的条数一致；`shape_tags` 和题面相符——`no_year` 题面没有年份，`no_metric` 题面没有数字指标，`open_ended` 是开放式问题，`multi_entity` 题面里有多个对象要对比。

## 5. 交卷前自己数一遍

- `task_results` 14 条，题号连续。
- 每条 `pass` 是 `false` 的题，`problems` 不是空的。
- `files_read` 里有你读过的每个文件，且只有第 3 节许可的三个。
- JSON 能正常解析。

## 6. 完成时报告什么

报告下面几项，然后停下：

1. 写了哪个文件（完整路径）。
2. 14 道题各过没过；没过的，毛病是哪几条。
3. 你自报的模型那一行。
4. 明说"只审卷：没改考卷、没跑检查、没存档"。
