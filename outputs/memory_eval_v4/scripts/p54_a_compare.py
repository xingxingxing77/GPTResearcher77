# -*- coding: utf-8 -*-
"""W1 vs v7 重跑 vs v7 封存 的逐块对比（plan/26 §4）。

读三个记分卡：frozen_v7_scorecard.json（封存读数）、frozen_v7r_scorecard.json（重跑）、
frozen_w1_scorecard.json（W1）。输出 work/w1_vs_v7r_comparison.json。
判读规则（plan/23 口径）：逐块差值 <7 个百分点视为噪声带宽内。
噪声定义：出题采样噪声 = W1 − v7r；链路噪声 = v7r − v7 封存（含库 118→123 与评分实现变化，plan/26 修订 1）。
"""
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/memory_eval_v4/frozen/work"
NOISE_PP = 7.0

cards = {}
for name, fn in (("v7_sealed", "frozen_v7_scorecard.json"),
                 ("v7_rerun", "frozen_v7r_scorecard.json"),
                 ("w1", "frozen_w1_scorecard.json")):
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
    if cards.get("v7_rerun") and cards.get("w1"):
        a, b = rate(cards["w1"], block, "ge_0.75"), rate(cards["v7_rerun"], block, "ge_0.75")
        if a is not None and b is not None:
            d = round(a - b, 2)
            r["sampling_noise_ge0.75_pp"] = d
            r["sampling_noise_in_band"] = abs(d) < NOISE_PP
    if cards.get("v7_sealed") and cards.get("v7_rerun"):
        a, b = rate(cards["v7_rerun"], block, "ge_0.75"), rate(cards["v7_sealed"], block, "ge_0.75")
        if a is not None and b is not None:
            d = round(a - b, 2)
            r["chain_noise_ge0.75_pp"] = d
            r["chain_noise_in_band"] = abs(d) < NOISE_PP
    rows.append(r)

guards = {}
for name, card in cards.items():
    if card:
        guards[name] = {"无关误召回": guard(card, "irrelevant_recall"),
                        "相关空返回": guard(card, "empty_relevant")}

out = {
    "note": "plan/26 §4 对比：本轮为校准轮，不设达标线；差值 <7 个百分点视为噪声带宽内（plan/23）。",
    "noise_band_pp": NOISE_PP,
    "blocks": rows,
    "guardrails": guards,
}
(WORK / "w1_vs_v7r_comparison.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

hdr = f"{'块':<10}" + "".join(f"{c+' ≥0.75':>14}" for c in ("v7封存", "v7重跑", "W1")) + f"{'采样噪声':>10}{'链路噪声':>10}"
print(hdr)
for r in rows:
    line = f"{r['block']:<10}"
    for c in ("v7_sealed", "v7_rerun", "w1"):
        v = r.get(f"{c}_ge0.75_pp")
        line += f"{'—' if v is None else str(v)+'%':>14}"
    for k in ("sampling_noise_ge0.75_pp", "chain_noise_ge0.75_pp"):
        v = r.get(k)
        line += f"{'—' if v is None else str(v)+'pp'+('✓' if r.get(k.replace('_ge0.75_pp','_in_band')) else '⚠'):>10}"
    print(line)
print(json.dumps(guards, ensure_ascii=False, indent=1))
