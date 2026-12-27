# plan121 evidence_189：代码注释重构与精简（2026-12-28）

本目录为“代码注释重构与精简（含注释自动同步检查）”全部证据，分支 `comment-refactor`，基线 `b09dd93`。

| 子目录 | 内容 |
|---|---|
| `audit_reports/` | 2026-12-27 只读探索四份报告 + 统计脚本与逐文件数据（自仓库外临时目录迁入） |
| `scripts/` | `snapshot_structure.py`（去文档字符串 AST 快照）、`scan_runtime_deps.py`（运行期依赖/工具指令/知识候选扫描）、`pilot_experiment.py`（3 文件副本试点）、`trim_comments.py`（首版精简脚本，仅作探索记录；最终采用只删整块纯复述短注释/横幅/纯重名文档字符串的安全规则）、`make_manifest.py` |
| `inventory/` | `runtime_deps.json` / `runtime_deps.md`：0 条运行期读取文档字符串命中；1 条测试读源码文本；913 条工具指令注释；1226 条带知识关键词的候选 |
| `pilot/` | 3 个代表文件（`default.py`、`evidence_relevance.py`、`report_writer.py`）副本实验：删全部文档字符串/全部 #/按准则的 AST 一致性与精简比例，`pilot_summary.md` |
| `baseline/` | 改动前/后结构快照（`structure_before.json`、`structure_final.json`、`structure_diff.json`）、全量测试日志（`pytest_baseline.log`、`pytest_final.log`）、编译日志、注释同步检查输出（`comment_sync_final.log`） |
| `batch_lists/` | 各批文件清单（批 1–7；批 7 tests 已回退未提交） |

关键结论：可执行结构（去文档字符串 AST）438 个文件逐字节一致（修改的 55 个产品文件逐文件确认）；注释 5,477→5,283 行（−3.5%，# 注释 −12.8%、文档字符串 −0.1%）；全量非联网非集成测试 1,419 passed / 1 既有失败（`tests/eval_scorers/test_plan69_tooling.py::test_v3_frozen_volume_loads_with_pinned_sha`，非本轮引入）；`scripts/check_comment_sync.py` 干净树退出 0、`--base b09dd93` 通过、18 条行为测试全过、存量豁免 138 条。

运行方式：命令统一用仓库 `.venv/Scripts/python.exe`，环境 `NO_PROXY=localhost,127.0.0.1,::1 PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1`。
