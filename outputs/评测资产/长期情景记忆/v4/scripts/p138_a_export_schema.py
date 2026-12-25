"""plan/69 第 2 步备料：从形状卷 v2 tasks.json 导出字段名与类型（只导结构，不导任何内容）。

输出：outputs/评测资产/工作记忆/形状卷/v3/spec/schema.json
- tasks.json 的递归字段结构（键名 + 类型）
- 资料文件排版说明（命名模式与排版，不含任何真实内容）
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
OUT = ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "spec"


def type_of(value):
    if isinstance(value, dict):
        return {k: type_of(v) for k, v in value.items()}
    if isinstance(value, list):
        if not value:
            return "list[empty]"
        seen = {}
        for v in value:
            k = type_of(v) if isinstance(v, (dict, list)) else type(v).__name__
            seen[json.dumps(k, ensure_ascii=False, sort_keys=True)] = k
        kinds = list(seen.values())
        return {"list": kinds[0] if len(kinds) == 1 else kinds}
    return type(value).__name__


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    src = json.loads((ROOT / "outputs/评测资产/工作记忆/形状卷/v2/frozen/tasks.json").read_text(encoding="utf-8"))
    schema = {
        "_说明": "本文件只有字段名与类型，没有任何真实题面内容。造卷时按此结构产出 tasks.json。",
        "tasks.json": {"tasks": {"list": type_of(src["tasks"][0])}},
        "顶层键": list(src.keys()),
        "任务数参考": len(src["tasks"]),
        "dossier_排版说明": {
            "目录模式": "dossier/<task_id>/<task_id>-E<n>.md 为证据资料（每题 4–6 篇），<task_id>-D<n>.md 为干扰资料（每题 3 篇）",
            "文件格式": "UTF-8 纯文本 markdown；正文用自然段（空行分段），可含小标题与简单表格；不需要 YAML 头",
            "篇幅": "每篇 300–800 字，独立成文，像一份真实的报告/新闻稿/纪要",
            "占位示例（内容必须全部自创，不得复用任何现有考卷的文字）": "标题（可选）\\n\\n第一段：围绕该资料主题的背景陈述。\\n\\n第二段：包含相关事实的陈述句。"
        },
    }
    (OUT / "schema.json").write_text(json.dumps(schema, ensure_ascii=False, indent=1), encoding="utf-8")
    print("written:", OUT / "schema.json")


if __name__ == "__main__":
    main()
