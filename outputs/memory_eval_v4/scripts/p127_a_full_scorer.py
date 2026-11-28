# -*- coding: utf-8 -*-
"""全量答案重评·评估员打分（p118_a 产出包 → ratings_part1-3）。

口径与报告 83 基线一致：同一份 score_prompt.md、同一评估模型 glm-5.3-flash
（AI 子代理评分，非真人）。300 题分 3 批各 100 题，每批一次评估调用；
解析缺项自动逐题补评。已存在的 ratings_partN.json 跳过（断点续跑）。
输出：rescore_full/ratings_part{1,2,3}.json
"""
import io
import json
import os
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
for _k in [k for k in os.environ if "PROXY" in k.upper()]:
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

from gpt_researcher.memory.gate_llm import make_anthropic_gate_call  # noqa: E402

PKG = ROOT / "outputs/memory_eval_v4/frozen/work/rescore_full"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    import re as _re
    m = _re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

evaluate = make_anthropic_gate_call(model="glm-5.3-flash", timeout_seconds=600.0)
PROMPT = (PKG / "score_prompt.md").read_text(encoding="utf-8")
BLIND = json.loads((PKG / "blind.json").read_text(encoding="utf-8"))
print("blind items:", len(BLIND), flush=True)


def render_items(items):
    rows = []
    for it in items:
        rows.append(f"### {it['item_id']}（{it['section']}）\n查询：{it['query']}\n答案：{it['answer_1']}")
    return "\n\n".join(rows)


def parse_scores(text):
    m = re.search(r"\{[\s\S]*\}", text or "")
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def valid(row):
    return isinstance(row, dict) and ("score_1" in row) and ("fabrication_1" in row)


async def main():
    for part_no in range(1, 4):
        out = PKG / f"ratings_part{part_no}.json"
        if out.exists():
            print(f"part{part_no} 已存在，跳过", flush=True)
            continue
        items = BLIND[(part_no - 1) * 100: part_no * 100]
        ids = [it["item_id"] for it in items]
        user = f"请评估以下 {len(items)} 条答案，按系统提示的维度输出 JSON。\n\n{render_items(items)}"
        ratings = {}
        for attempt in range(3):
            try:
                text = await evaluate(
                    messages=[{"role": "system", "content": PROMPT},
                              {"role": "user", "content": user}],
                    model="glm-5.3-flash", temperature=0.0, max_tokens=4096,
                )
            except Exception as exc:
                print(f"part{part_no} attempt{attempt + 1} 调用异常: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
                await asyncio.sleep(10)
                continue
            ratings = parse_scores(text)
            got = {k for k in ids if valid(ratings.get(k))}
            print(f"part{part_no} attempt{attempt + 1}: 解析 {len(got)}/{len(ids)}", flush=True)
            if len(got) == len(ids):
                break
            missing = [it for it in items if it["item_id"] not in got]
            if missing:
                fix_user = ("上一轮有漏评条目，请只补充这些条目的评分（同样格式输出 JSON）：\n\n"
                            + render_items(missing))
                try:
                    text2 = await evaluate(
                        messages=[{"role": "system", "content": PROMPT},
                                  {"role": "user", "content": fix_user}],
                        model="glm-5.3-flash", temperature=0.0, max_tokens=4096,
                    )
                    for k, v in parse_scores(text2).items():
                        ratings.setdefault(k, v)
                except Exception as exc:
                    print(f"part{part_no} 补评异常: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
            got = {k for k in ids if valid(ratings.get(k))}
            if len(got) == len(ids):
                break
        out.write_text(json.dumps(ratings, ensure_ascii=False, indent=1), encoding="utf-8")
        n_ok = sum(1 for k in ids if valid(ratings.get(k)))
        print(f"part{part_no} 写盘：{n_ok}/{len(ids)} 有效", flush=True)
    print("SCORING DONE", flush=True)


import asyncio  # noqa: E402
asyncio.run(main())
