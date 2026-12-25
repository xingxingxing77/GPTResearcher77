# -*- coding: utf-8 -*-
"""plan/27 §3.2：v8 vs W1 vs v7 重跑 三卷逐块对比（校准轮，不设达标线）。

注意：v8 在扩库后的 ~200 条库上跑，W1/v7r 在 123 条库上跑；
跨库差值包含"检索干扰变多"的效应，只作方向性参考；逐块差值仍按 ±7pp 噪声带标注。
输出：frozen/work/v8_vs_w1_vs_v7r_comparison.json
"""
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
NOISE_PP = 7.0

cards = {}
for name, fn in (("v7_rerun", "frozen_v7r_scorecard.json"),
                 ("w1", "frozen_w1_scorecard.json"),
                 ("v8", "frozen_v8_scorecard.json")):
    p = WORK / fn
    cards[name] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    if cards[name] is None:
        print(f"[warn] 缺记分卡: {fn}")

BLOCKS = ["单记忆直接", "双记忆直接", "部分-可回答", "部分-数据缺口"]


def rate(card, block, field):
    b = card["blocks"].get(block, {})
    n = b.get("n") or 0
    v = b.get(field)
    return None if not n or v is None else round(100.0 * v / n, 2)


def guard(card, key):
    g = card.get(key, {})
    hit = g.get("hit", g.get("count"))
    den = g.get("denominator", 0) or 1
    return {"hit": hit, "denominator": den, "rate_pp": round(100.0 * hit / den, 2)}


rows = []
for block in BLOCKS:
    r = {"block": block}
    for name, card in cards.items():
        if card:
            r[f"{name}_ge0.75_pp"] = rate(card, block, "ge_0.75")
            r[f"{name}_ge0.5_pp"] = rate(card, block, "ge_0.5")
            r[f"{name}_mean"] = card["blocks"].get(block, {}).get("mean")
            r[f"{name}_n"] = card["blocks"].get(block, {}).get("n")
    if cards.get("v8") and cards.get("v7_rerun"):
        a, b = rate(cards["v8"], block, "ge_0.75"), rate(cards["v7_rerun"], block, "ge_0.75")
        if a is not None and b is not None:
            d = round(a - b, 2)
            r["v8_minus_v7r_ge0.75_pp"] = d
            r["in_noise_band"] = abs(d) < NOISE_PP
    rows.append(r)

guards = {}
for name, card in cards.items():
    if card:
        guards[name] = {"无关误召回": guard(card, "irrelevant_recall"),
                        "相关空返回": guard(card, "empty_relevant")}

out = {
    "note": ("plan/27 §3.2 三卷对比：v8 在扩库后跑、W1/v7r 在 123 条库跑，跨库差值含检索干扰效应，"
             "只作方向性参考；逐块差值 <7 个百分点视为噪声带宽内（plan/23）。本轮校准轮，不设达标线。"),
    "noise_band_pp": NOISE_PP,
    "cards_present": {k: bool(v) for k, v in cards.items()},
    "blocks": rows,
    "guardrails": guards,
}
(WORK / "v8_vs_w1_vs_v7r_comparison.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

hdr = f"{'块':<12}" + "".join(f"{c+' ≥0.75':>14}" for c in ("v7重跑", "W1", "v8")) + f"{'v8-v7r':>10}"
print(hdr)
for r in rows:
    line = f"{r['block']:<12}"
    for c in ("v7_rerun", "w1", "v8"):
        v = r.get(f"{c}_ge0.75_pp")
        line += f"{'—' if v is None else str(v)+'%':>14}"
    v = r.get("v8_minus_v7r_ge0.75_pp")
    line += f"{'—' if v is None else str(v)+'pp'+('✓' if r.get('in_noise_band') else '⚠'):>10}"
    print(line)
print(json.dumps(guards, ensure_ascii=False, indent=1))
