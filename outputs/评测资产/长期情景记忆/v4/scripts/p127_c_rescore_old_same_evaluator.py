# -*- coding: utf-8 -*-
"""全量重评·同评估员对照（p127_d 前置）：用今天的评估员重评报告 83 旧包答案。

目的：钉死两轮评估员宽严漂移——同一份旧答案，旧轮评分 vs 今天评分的差 = 评估员漂移；
今天评估员下 旧答案 vs 新答案 的差 = 同评估员下的真实分差。
只评 direct_single（80）与 partial（60）两块。输出：rescore_full/ratings_old_rescored_{single,partial}.json
"""
import asyncio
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

PKG = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/rescore_full"
OLD = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/rescore_full_report83_baseline"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

evaluate = make_anthropic_gate_call(model="glm-5.3-flash", timeout_seconds=600.0)
PROMPT = (PKG / "score_prompt.md").read_text(encoding="utf-8")
KEY = json.loads((OLD / "key.json").read_text(encoding="utf-8"))
ANS = json.loads((OLD / "answers.json").read_text(encoding="utf-8"))
NEWKEY = json.loads((PKG / "key.json").read_text(encoding="utf-8"))
v8 = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
LABEL = {q["id"]: q.get("label") for q in v8}


def render(items):
    rows = [f"### {it['item_id']}（{LABEL[it['qid']]}）\n查询：{ANS[it['qid']]['query']}\n答案：{ANS[it['qid']]['answer']}"
            for it in items]
    return "\n\n".join(rows)


def parse(text):
    m = re.search(r"\{[\s\S]*\}", text or "")
    if not m:
        return {}
    try:
        d = json.loads(m.group(0))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


async def score_batch(items):
    user = f"请评估以下 {len(items)} 条答案，按系统提示的维度输出 JSON。\n\n{render(items)}"
    ratings = {}
    for attempt in range(3):
        try:
            text = await evaluate(messages=[{"role": "system", "content": PROMPT},
                                            {"role": "user", "content": user}],
                                  model="glm-5.3-flash", temperature=0.0, max_tokens=4096)
        except Exception as exc:
            print(f"attempt{attempt + 1} 异常: {type(exc).__name__}: {str(exc)[:100]}", flush=True)
            await asyncio.sleep(10)
            continue
        ratings = parse(text)
        got = {k for k in ratings if isinstance(ratings.get(k), dict) and "score_1" in ratings[k]}
        print(f"attempt{attempt + 1}: 解析 {len(got)}/{len(items)}", flush=True)
        if len(got) >= len(items):
            break
        missing = [it for it in items if it["item_id"] not in got]
        if missing:
            fix = ("上一轮有漏评条目，请只补充这些条目的评分（同样格式输出 JSON）：\n\n" + render(missing))
            try:
                t2 = await evaluate(messages=[{"role": "system", "content": PROMPT},
                                             {"role": "user", "content": fix}],
                                    model="glm-5.3-flash", temperature=0.0, max_tokens=4096)
                for k, v in parse(t2).items():
                    ratings.setdefault(k, v)
            except Exception as exc:
                print(f"补评异常: {type(exc).__name__}", flush=True)
        got = {k for k in ratings if isinstance(ratings.get(k), dict) and "score_1" in ratings[k]}
        if len(got) >= len(items):
            break
    return ratings


async def main():
    old_qid = {v: k for k, v in KEY.items()}
    for name, block in (("single", "direct_single"), ("partial", "partial")):
        out = PKG / f"ratings_old_rescored_{name}.json"
        if out.exists():
            print(name, "已存在，跳过", flush=True)
            continue
        items = [{"item_id": old_qid[qid], "qid": qid} for qid in LABEL
                 if LABEL.get(qid) == block and qid in old_qid]
        print(f"{name}: {len(items)} 条（今天评估员重评旧包答案）", flush=True)
        ratings = await score_batch(items)
        out.write_text(json.dumps(ratings, ensure_ascii=False, indent=1), encoding="utf-8")
        n = sum(1 for it in items if isinstance(ratings.get(it["item_id"]), dict) and "score_1" in ratings[it["item_id"]])
        print(f"{name} 写盘: {n}/{len(items)}", flush=True)
    print("RESCORE OLD DONE", flush=True)


asyncio.run(main())
