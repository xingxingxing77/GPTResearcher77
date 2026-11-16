# -*- coding: utf-8 -*-
"""方向 A 第 2 步：在本地来源页缓存里核对 35 条数据缺口的事实是否存在（只读）。

做法：
- 每条查询配一组关键词（缺失事实的名称/数字/实体）；
- 先搜该查询证据记忆自己的缓存来源页（in-evidence）；
- 再全局搜全部缓存页（global，最多 3 条上下文），用于发现跨记忆来源；
- 输出命中片段，供人工判定“事实在页内 / 不在页内”。

输出：dev/p36_source_probe.md / .json
"""
import json
import re
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"

KEYWORDS = {
    "D011": ["e5", "多语言", "准确率", "MRR", "nDCG", "召回率"],
    "D012": ["显存", "8GB", "1024", "GPU", "内存"],
    "D013": ["召回率", "中文", "e5", "MRR", "nDCG", "C-MTEB"],
    "D031": ["印度", "日本", "销量", "万辆", "电动汽车"],
    "D032": ["吉利", "银河", "毛利", "利润率"],
    "D051": ["版权", "审查", "模板", "流程", "政策"],
    "D053": ["州法", "算法备案", "中国", "美国", "冲突"],
    "D054": ["商业秘密", "摘要", "公开", "平衡"],
    "D071": ["内蒙古", "新疆", "风电", "万千瓦", "新增装机"],
    "D072": ["西北", "华北", "弃光", "弃风", "3.2%"],
    "D073": ["组件价格", "光伏组件", "价格", "下降"],
    "D074": ["广东", "江苏", "海上风电", "万千瓦"],
    "D093": ["MoM-z14", "金属丰度", "寂静星系", "氧丰度"],
    "D094": ["IRS 3", "IRS3", "质量", "太阳质量"],
    "D112": ["团队", "验证", "宏观量子", "超导", "隧穿"],
    "D113": ["2005", "诺贝尔", "物理学奖", "霍尔"],
    "D131": ["中性原子", "离子阱", "超导", "对比", "优势"],
    "D132": ["Kyber", "CRYSTALS", "NIST", "格密码", "性能"],
    "D133": ["分子对接", "药物", "案例", "量子"],
    "D151": ["三星", "2nm", "良率"],
    "D152": ["中芯国际", "N+2", "产能", "万片"],
    "D154": ["ASML", "EUV", "光刻", "出口", "荷兰"],
    "D171": ["ETS", "碳价", "欧元", "吨"],
    "D172": ["CBAM", "印度", "钢铁"],
    "D174": ["CCER", "方法学", "自愿减排"],
    "D193": ["胚胎", "基因编辑", "条例", "刑法", "立法"],
    "F008": ["显存", "GB", "GPU", "内存", "7B"],
    "F023": ["海上风电", "累计", "659"],
    "F029": ["寂静", "质量", "太阳质量", "120亿"],
    "F030": ["宜居", "行星", "光年", "TRAPPIST", "Kepler"],
    "F036": ["毫开尔文", "mK", "温度", "隧穿"],
    "F044": ["摘要", "字段", "颗粒度", "模板", "篇幅"],
    "F055": ["研发周期", "缩短", "新药", "成功率"],
    "F060": ["实体清单", "65", "名单", "公司"],
    "F069": ["碳价", "涨幅", "扩容", "元/吨"],
}


def main():
    data = json.loads((DEV / "p36_gap_checklist.json").read_text(encoding="utf-8"))
    manifest = json.loads((DEV / "source_pages_manifest.json").read_text(encoding="utf-8"))
    url2page = {
        m["url"]: m
        for m in manifest
        if m.get("ok") and m.get("path")
    }
    # 全局页表：path -> (url, text)
    page_cache = {}

    def get_text(path):
        if path not in page_cache:
            fp = ROOT / path.replace("\\", "/")
            page_cache[path] = fp.read_text(encoding="utf-8", errors="ignore") if fp.exists() else ""
        return page_cache[path]

    out = {"rows": []}
    md = ["# 数据缺口来源页探针（第 2 步）", "", "关键词命中只代表“页面里出现相关词”，是否真的回答缺失事实需人工读上下文。", ""]
    for row in data["rows"]:
        qid = row["qid"]
        kws = KEYWORDS.get(qid, [])
        ev_pages = {}
        for m in row["evidence_memories"]:
            for s in m.get("sources", []):
                if s.get("cached"):
                    ev_pages[s["url"]] = s["path"]
        result = {"qid": qid, "dataset": row["dataset"], "query": row["query"], "missing": row["missing"], "keywords": kws, "in_evidence": [], "global_only": []}
        md.append(f"## {qid}（{row['dataset']}）{row['query']}")
        md.append("")
        md.append(f"- missing：{row.get('missing') or ''}")
        md.append(f"- 关键词：{'、'.join(kws)}")
        md.append("")
        for kw in kws:
            # in-evidence pages
            for url, path in ev_pages.items():
                text = get_text(path)
                hits = [m.start() for m in re.finditer(re.escape(kw), text, flags=re.I)][:2]
                for i in hits:
                    snip = text[max(0, i - 100):i + 180].replace("\n", " ")
                    title = url2page.get(url, {}).get("title", "")
                    result["in_evidence"].append({"kw": kw, "url": url, "title": title, "snippet": snip})
                    md.append(f"- [证据页][{kw}] {title[:40]} … {snip}")
        # global pages only if no in-evidence hit for the row's rarest keyword
        rare = kws[0] if kws else ""
        has_in_evidence = len(result["in_evidence"]) > 0
        if not has_in_evidence and rare:
            for url, meta in url2page.items():
                if url in ev_pages:
                    continue
                text = get_text(meta["path"])
                hits = [m.start() for m in re.finditer(re.escape(rare), text, flags=re.I)][:1]
                for i in hits:
                    snip = text[max(0, i - 100):i + 180].replace("\n", " ")
                    result["global_only"].append({"kw": rare, "url": url, "title": meta.get("title", ""), "snippet": snip})
                    md.append(f"- [全局页][{rare}] {meta.get('title','')[:40]} … {snip}")
        result["in_evidence_hit_count"] = len(result["in_evidence"])
        result["global_only_hit_count"] = len(result["global_only"])
        md.append("")
        md.append(f"- 小结：证据页命中 {result['in_evidence_hit_count']} 处，全局补充命中 {result['global_only_hit_count']} 处")
        md.append("")
        out["rows"].append(result)
    (DEV / "p36_source_probe.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    (DEV / "p36_source_probe.md").write_text("\n".join(md), encoding="utf-8")
    print("probe rows", len(out["rows"]))


if __name__ == "__main__":
    main()
