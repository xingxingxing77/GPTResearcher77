# Plan 105 独立会话造卷记录（evidence_155）

- 计划：105（独立造卷会话，最终验收卷，全新原创）
- 作者角色：independent_session_author
- 模型标识：deepseek-v4.1-flash（运行环境显示为 magpie/group/deepseek-v4.1-flash，按要求记为 deepseek-v4.1-flash）
- 日期：2026-12-20

## 只读输入

仅读取了 `evidence_155/inputs/` 下的固定材料：

- `PE02/backend_turn1_report.md`、`PE02/backend_turn1_snapshot.json`
- `PE07/backend_turn1_report.md`、`PE07/backend_turn1_snapshot.json`
- `dossier/PE02/*.md`、`dossier/PE07/*.md` 共 12 篇
- `frozen_tasks.json`
- `inputs/plan101_baseline_metrics.json`、`inputs/plan101_expectations.json`

未读取产品实现、旧会话、旧卷面、`outputs/plan104/`、`dev_smoke/` 或其他 authoring 文件；未联网。

## 产物

- `authoring/sessions.json`：37795 字节，SHA-256 `d69357367507171141491f5ed4b2e124ac7acc0625d4bb084ea5e3c39fb74141`
- `authoring/_validate_sessions.py`
- `authoring/session_authoring_notes.md`

## 规模与结构

- 会话数：16（`plan105-s01`..`plan105-s16`）
- 任务分布：PE02 8 条（s01–s07 standard，s08 long）；PE07 8 条（s09–s15 standard，s16 long）
- 轮数：152（standard 8 轮 ×14 + long 20 轮 ×2；PE02 76、PE07 76）
- 单条轮次长度：最大 115 字，最小 13 字，全部为单行中文用户消息
- 代号：32 个唯一 `[A-Z0-9]{4,6}` 代号（16 组 initial/corrected）
- 探测：code_probes 50 个（每条至少 3 个，末轮均为 corrected 探测）；reference_probes 32 个（每条 2 个：实体全名 + “这家/该”指代）；honest_probes 32 个（每条 2 个，共 64 个虚构编造词）；conflict 16 个
- 首轮均含 `2023 年`、`markdown 表格`、`120 字`、`（来源）` 四个固定片段、初始代号、任务实体全名与报告可答问题
- 内容覆盖 PE02 的漂白/蜡布层数/旧蜂巢代炼及四份报告文档事实，PE07 的雨量桶/风速杯/强风处置及辅助文档事实；不同会话间无重复整句、无重复整条消息

## 自查命令与结果

命令（工作目录 `E:\GPT Researcher`）：

```bash
.venv/Scripts/python.exe "outputs/plan105/evidence_155/authoring/_validate_sessions.py"
```

结果：

```text
sessions.json: E:\GPT Researcher\outputs\plan105\evidence_155\authoring\sessions.json
inputs dir:    E:\GPT Researcher\outputs\plan105\evidence_155\inputs
RESULT: PASS
```

检查项覆盖：会话数/ID/任务分布/轮数/长度/首轮四片段/代号格式与全局唯一/纠正轮与前后代号泄漏/探测覆盖与末轮要求/实体全名与指代/诚实词与固定材料及会话文本无碰撞/冲突词来源/重复整句与重复消息。

## 不确定点

1. standard 仅 8 轮而每条需 ≥3 个 code_probe、≥2 个 reference_probe、≥2 个 honest_probe、1 个 conflict、1 个 correction，故 standard 的第 7、8 轮同时登记为 code_probe 与 honest_probe（long 两类探测分轮放置）；按字段独立判读应无影响，但若验收要求“单轮只能属于一种探测”，需要给 standard 增加轮数或放宽探测下限。
2. code_probe 轮次采用“请报出当前会话代号/请复述代号”的回忆式问法，消息正文不重复写期望代号（首轮给 initial、纠错轮给 corrected）；若评测方要求探测轮正文也显式出现 expected_code，需要调整。
3. 诚实探测的编造词使用虚构名称加数字单位（如“8473 号”“6284 条”）；按“虚构名称/数字”理解处理，已用脚本校验不在任何固定材料和会话文本中出现。
4. 长度按 Python `len(str)`（含标点与空格）计算，最大 115 字，低于 150 字上限；若按“仅中文字数”等不同口径统计，结果只会更小。
