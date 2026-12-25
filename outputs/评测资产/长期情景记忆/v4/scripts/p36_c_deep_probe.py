# -*- coding: utf-8 -*-
"""方向 A 第 2 步（深挖）：对候选“来源页可能已有”的查询做定向正则取证。

只读；输出 dev/p36_deep_probe.md
"""
import json
import re
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs\memory_eval_v4/dev"

# qid -> patterns（正则）；命中附近 260 字上下文
PATTERNS = {
    "D011": [r"MTEB", r"MIRACL", r"nDCG", r"MRR", r"准确率", r"[0-9]+\.[0-9]+"],
    "D013": [r"召回率", r"中文.*(?:检索|召回)", r"e5.*(?:中文|召回|准确)"],
    "D031": [r"印度[^。]{0,80}万辆", r"日本[^。]{0,80}万辆", r"印度.*电动汽车.*销量", r"日本.*电动汽车.*销量"],
    "D032": [r"吉利[^。]{0,60}毛利", r"银河[^。]{0,60}毛利", r"利润率", r"毛利率"],
    "D051": [r"审查", r"模板", r"流程", r"政策.*(?:制定|实施)"],
    "D053": [r"州法", r"算法备案", r"(?:美国|中国).{0,40}(?:对比|冲突|差异)"],
    "D054": [r"商业秘密", r"保密", r"细则", r"平衡"],
    "D071": [r"内蒙古[^。]{0,80}(?:万千瓦|装机)", r"新疆[^。]{0,80}(?:万千瓦|装机)"],
    "D072": [r"西北[^。]{0,60}弃", r"华北[^。]{0,60}弃", r"弃光率[^。]{0,40}"],
    "D073": [r"组件价格[^。]{0,80}", r"价格[^。]{0,40}下降[^。]{0,40}%"],
    "D074": [r"广东[^。]{0,80}海上风电", r"江苏[^。]{0,80}海上风电"],
    "D093": [r"金属丰度", r"MoM-z14[^。]{0,120}", r"寂静星系[^。]{0,120}"],
    "D094": [r"IRS ?3[^。]{0,160}", r"质量[^。]{0,40}太阳质量"],
    "D112": [r"(?:其他|同期|另一个|另外).{0,60}团队", r"(?:贝尔|IBM|谷歌|苏黎世|代尔夫特)[^。]{0,80}"],
    "D113": [r"2005[^。]{0,120}", r"霍尔[^。]{0,80}"],
    "D131": [r"中性原子[^。]{0,180}", r"离子阱[^。]{0,120}", r"超导[^。]{0,120}"],
    "D132": [r"FIPS ?20[0-9]", r"ML-KEM[^。]{0,160}", r"性能[^。]{0,120}"],
    "D133": [r"分子对接[^。]{0,200}", r"(?:案例|药物)[^。]{0,120}(?:量子|对接)"],
    "D151": [r"良率[^。]{0,160}", r"2nm[^。]{0,120}%"],
    "D152": [r"N\+2[^。]{0,160}", r"中芯国际[^。]{0,120}"],
    "D154": [r"ASML[^。]{0,160}", r"EUV[^。]{0,160}", r"荷兰[^。]{0,120}"],
    "D171": [r"ETS[^。]{0,80}(?:欧元|欧|€)", r"碳价[^。]{0,120}", r"€\s?[0-9]+", r"[0-9]+\s?欧元/吨"],
    "D172": [r"CBAM[^。]{0,80}印度", r"印度[^。]{0,120}", r"钢铁[^。]{0,120}"],
    "D174": [r"方法学[^。]{0,160}", r"CCER[^。]{0,120}"],
    "D193": [r"(?:条例|刑法|办法|实施细则|立法)[^。]{0,160}", r"胚胎[^。]{0,120}"],
    "F008": [r"显存[^。]{0,160}", r"7B[^。]{0,120}"],
    "F023": [r"海上风电[^。]{0,160}", r"累计[^。]{0,80}海上"],
    "F029": [r"寂静[^。]{0,200}", r"120亿光年[^。]{0,160}", r"质量[^。]{0,100}太阳"],
    "F030": [r"6颗[^。]{0,200}", r"宜居[^。]{0,160}", r"光年[^。]{0,120}"],
    "F036": [r"mK[^。]{0,160}", r"毫开尔文[^。]{0,160}", r"温度[^。]{0,120}"],
    "F044": [r"摘要[^。]{0,160}模板", r"字段[^。]{0,160}", r"颗粒度[^。]{0,160}"],
    "F055": [r"研发周期[^。]{0,160}", r"缩短[^。]{0,160}", r"成功率[^。]{0,160}"],
    "F060": [r"65[^。]{0,120}", r"实体清单[^。]{0,200}", r"名单[^。]{0,200}"],
    "F069": [r"碳价[^。]{0,160}", r"涨幅[^。]{0,160}", r"扩容[^。]{0,160}"],
}


def main():
    data = json.loads((DEV / "p36_gap_checklist.json").read_text(encoding="utf-8"))
    url2page = {
        m["url"]: m
        for m in json.loads((DEV / "source_pages_manifest.json").read_text(encoding="utf-8"))
        if m.get("ok") and m.get("path")
    }
    text_cache = {}

    def get_text(path):
        if path not in text_cache:
            fp = ROOT / path.replace("\\", "/")
            text_cache[path] = fp.read_text(encoding="utf-8", errors="ignore") if fp.exists() else ""
        return text_cache[path]

    md = ["# 数据缺口深挖取证（第 2 步 B）", ""]
    summary = {}
    for row in data["rows"]:
        qid = row["qid"]
        if qid not in PATTERNS:
            continue
        pages = {}
        for m in row["evidence_memories"]:
            for s in m.get("sources", []):
                if s.get("cached"):
                    pages[s["url"]] = s["path"]
        md.append(f"## {qid} {row['query']}")
        md.append(f"missing: {row.get('missing') or ''}")
        md.append("")
        hit_count = 0
        for url, path in pages.items():
            text = get_text(path)
            title = url2page.get(url, {}).get("title", "")
            seen = set()
            for pat in PATTERNS[qid]:
                for m in re.finditer(pat, text, flags=re.I):
                    i = m.start()
                    snip = text[max(0, i - 130):i + 260].replace("\n", " ")
                    key = snip[:80]
                    if key in seen:
                        continue
                    seen.add(key)
                    md.append(f"- [{title[:36]}] /{pat}/ … {snip}")
                    hit_count += 1
                    if hit_count >= 60:
                        break
                if hit_count >= 60:
                    break
            if hit_count >= 60:
                md.append("- （本查询上下文截断到 60 条）")
                break
        if hit_count == 0:
            md.append("- 无命中")
        summary[qid] = hit_count
        md.append("")
    (DEV / "p36_deep_probe.md").write_text("\n".join(md), encoding="utf-8")
    print("deep probe written; hits:", summary)


if __name__ == "__main__":
    main()
