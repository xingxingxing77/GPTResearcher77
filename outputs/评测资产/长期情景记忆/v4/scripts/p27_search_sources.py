# -*- coding: utf-8 -*-
"""第1步分诊：在本地来源页缓存里核对 D146/D192 的关键事实是否存在。只读。"""
import json
import re
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
man = json.loads((DEV / "source_pages_manifest.json").read_text(encoding="utf-8"))
url2path = {m["url"]: m.get("path") for m in man if m.get("ok") and m.get("path")}

targets = {
    "5af13502": [
        "https://ciss.tsinghua.edu.cn/info/zmgx/9011",
        "https://www.spdbi.com/getfile/index/action/images/name/%E7%BE%8E%E5%95%86%E5%8A%A1%E9%83%A8%E5%8D%8A%E5%AF%BC%E4%BD%93%E5%87%BA%E5%8F%A3%E7%AE%A1%E5%88%B6%E6%96%B0%E8%A7%84%E8%A7%A3%E8%AF%BB%EF%BC%9A%E8%BF%9B%E4%B8%80%E6%AD%A5%E5%B7%A9%E5%9B%BA%E7%BE%8E%E5%85%88%E8%BF%9B%E7%AE%97%E5%8A%9B%E8%8A%AF%E7%89%87%E9%A2%86%E5%85%88%E5%9C%B0%E4%BD%8D_%E6%B5%A6%E9%93%B6%E5%9B%BD%E9%99%85%E7%A0%94%E7%A9%B6.pdf",
    ],
    "52fed2ce": [
        "https://www.genscript.com.cn/base-prime-editing-nuclease.html",
        "https://html.rhhz.net/XMSYXB/html/2024/4/1714093206136-371325216.htm",
        "https://www.ubigene.com/literature/prime-editing-breakthrough",
    ],
}
keywords = {
    "5af13502": ["国内政治", "政治", "动因", "两党", "选举", "国会"],
    "52fed2ce": ["spegRNA", "PBS", "RTT", "设计", "pegRNA"],
}

out = []
for mid, urls in targets.items():
    out.append(f"######## {mid} ########")
    for u in urls:
        p = url2path.get(u)
        out.append(f"--- {u[:90]} -> {p}")
        if not p:
            out.append("  NOT IN MANIFEST")
            continue
        fp = ROOT / p.replace(chr(92), "/")
        if not fp.exists():
            out.append("  FILE MISSING")
            continue
        text = fp.read_text(encoding="utf-8", errors="ignore")
        out.append(f"  chars={len(text)}")
        for kw in keywords[mid]:
            hits = [m.start() for m in re.finditer(kw, text)][:2]
            if not hits:
                out.append(f"  [{kw}] NOT FOUND")
            for i in hits:
                out.append(f"  [{kw}] ..." + text[max(0, i - 120):i + 220].replace(chr(10), " ") + "...")
(DEV / "p27_source_search.md").write_text("\n".join(out), encoding="utf-8")
print("written", DEV / "p27_source_search.md")
