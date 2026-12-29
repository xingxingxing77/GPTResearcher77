# plan121 evidence_190：代码注释彻底删除与零注释门禁（2026-12-29）

按用户 2026-12-29 裁定：首轮保守精简（−3.5%）未解决“注释带偏 AI”的问题，改为删除扫描范围内全部文档字符串与普通注释，保留工具指令/shebang/编码行。

| 文件 | 内容 |
|---|---|
| `scripts/strip_all_comments.py` | 删除全部 docstring 与普通注释（保留 noqa/type: ignore/pragma/shebang/coding） |
| `scan_all_comments.json` | 删除前全量清单：1,288 个 docstring、2,030 条注释（含 107 条工具指令） |
| `contract_docstrings.txt` | 删除前含契约/不变量/失败语义/回滚的 docstring 原文摘要（已整理进知识库 04 §9.1） |
| `final_stats.json` | 删除后统计：415 个文件、0 docstring、0 普通注释（只留工具指令与 shebang/编码行） |
| `pytest_after_strip.log` | 全量非联网非集成测试：1,413 passed / 1 既有失败（v3 指纹夹具） |

唯一运行期依赖：`tests/tools/test_mcp_loop_flow.py` 的 `@tool` 默认把函数 docstring 当工具描述，改为 `@tool(description="返回固定内容的测试工具")`。

门禁：`scripts/check_comment_sync.py` 改为零注释门禁（`docstring` 与 `comment` 两类违规，无豁免基线），接入 `.github/workflows/ci.yml` 第一层 `layer1-static`；`tests/tools/test_comment_sync.py` 12 条测试全过。
