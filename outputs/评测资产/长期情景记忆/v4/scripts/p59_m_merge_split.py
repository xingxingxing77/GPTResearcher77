# -*- coding: utf-8 -*-
"""把 D3a+D3b（D4a+D4b）两个 10 题子调用合并回 w8_raw_D3.json / w8_raw_D4.json。

背景：D3/D4 单次 20 题调用两次都把 65536 输出上限耗在思考上（text 0），
改为每批两个 10 题子调用；allowed 池不重叠（B[0:20] / B[20:40]），
全卷配对唯一与每条记忆恰好 2 次的结构不变。
p59_d 仍按原 13 批校验（读合并后的 response_text）。
"""
import hashlib
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"

for parent, parts in (("D3", ("D3a", "D3b")), ("D4", ("D4a", "D4b"))):
    merged = []
    hashes = {}
    for part in parts:
        raw = json.loads((WORK / f"w8_raw_{part}.json").read_text(encoding="utf-8"))
        hashes[part] = hashlib.sha256((WORK / f"w8_raw_{part}.json").read_bytes()).hexdigest()
        text = raw["response_text"]
        data = json.loads(text[text.find("{"):text.rfind("}") + 1])
        merged.extend(data["queries"])
    merged.sort(key=lambda q: q["id"])
    ids = [q["id"] for q in merged]
    assert len(ids) == 20 and len(set(ids)) == 20, (parent, len(ids))
    payload = json.dumps({"counts": {"direct_double": 20}, "queries": merged}, ensure_ascii=False, indent=1)
    out = {
        "batch": parent, "label": "direct_double",
        "merged_from": list(parts), "part_sha256": hashes,
        "model": "glm-5.3-flash", "base_url": "https://ark.cn-beijing.volces.com/api/coding",
        "transport": "SSE 流式；因单次调用思考耗尽 65536 输出上限，拆成两个 10 题子调用后合并",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "response_text": payload,
        "response_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
    }
    (WORK / f"w8_raw_{parent}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[merged] {parent} <- {parts}: {len(merged)} 条")
