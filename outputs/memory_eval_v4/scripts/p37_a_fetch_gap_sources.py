# -*- coding: utf-8 -*-
"""方向 A 扩语料：抓取 5 条冻结集纯缺口的权威来源（可续跑）。

输出：
- .tmp/pages/<sha1>.txt（网页正文或 PDF 抽取文本）
- outputs/memory_eval_v4/data_gap_treatment/source_fetch_manifest.json
"""
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(r"E:\GPT Researcher")
PAGE_DIR = ROOT / ".tmp/pages"
OUT = ROOT / "outputs/memory_eval_v4/data_gap_treatment"
MANIFEST = OUT / "source_fetch_manifest.json"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

URLS = {
    # F029 寂静星系质量
    "F029_ntu": "https://www.ntu.edu.tw/spotlight/2025/2342_20250122.html",
    "F029_paper": "https://iopscience.iop.org/article/10.3847/1538-4357/ad98ef",
    # F044 训练数据摘要模板
    "F044_eu_template": "https://digital-strategy.ec.europa.eu/en/library/explanatory-notice-and-template-public-summary-training-content-general-purpose-ai-models",
    "F044_williamfry": "https://www.williamfry.com/knowledge/eu-releases-ai-training-data-template/",
    "F044_securiti": "https://securiti.ai/eu-publishes-template-for-public-summaries-of-ai-training-content/",
    # F055 量子药物研发周期
    "F055_mckinsey": "https://www.mckinsey.com/industries/life-sciences/our-insights/the-quantum-revolution-in-pharma-faster-smarter-and-more-precise",
    "F055_ddw": "https://www.ddw-online.com/how-quantum-computing-is-revolutionising-drug-development-34423-202504/",
    # F060 实体清单
    "F060_fedreg_api": "https://www.federalregister.gov/api/v1/documents/2025-17893.json",
    "F060_bis_press": "https://www.bis.gov/press-release/commerce-further-restricts-chinas-artificial-intelligence-advanced-computing-capabilities",
    # F069 碳价
    "F069_xinhua": "http://www.news.cn/fortune/20260101/f1a3e548d93c4fc7bcf00efc409daaed/c.html",
    "F069_mee_pdf": "https://www.mee.gov.cn/ywgz/ydqhbh/wsqtkz/202509/W020250927515316322073.pdf",
}


def page_path(url):
    return PAGE_DIR / (hashlib.sha1(url.encode("utf-8")).hexdigest() + ".txt")


def html_text(content):
    soup = BeautifulSoup(content, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        tag.decompose()
    text = soup.get_text("\n")
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def pdf_text(content):
    from pypdf import PdfReader
    import io
    reader = PdfReader(io.BytesIO(content))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def fetch(key, url):
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"})
    try:
        resp = session.get(url, timeout=60, allow_redirects=True)
        ctype = resp.headers.get("content-type", "")
        if "pdf" in ctype or url.lower().endswith(".pdf"):
            text = pdf_text(resp.content)
        elif "json" in ctype:
            text = json.dumps(resp.json(), ensure_ascii=False, indent=1)
        else:
            text = html_text(resp.text)
        ok = len(text.strip()) >= 200
        path = ""
        if ok:
            p = page_path(url)
            p.write_text(text, encoding="utf-8")
            path = str(p.relative_to(ROOT))
        return {"key": key, "url": url, "ok": ok, "status": resp.status_code, "chars": len(text), "path": path, "error": ""}
    except Exception as exc:
        return {"key": key, "url": url, "ok": False, "status": None, "chars": 0, "path": "", "error": f"{type(exc).__name__}: {exc}"}


def main():
    PAGE_DIR.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    done = {}
    if MANIFEST.exists():
        for row in json.loads(MANIFEST.read_text(encoding="utf-8")):
            done[row["key"]] = row
    for key, url in URLS.items():
        if key in done and done[key].get("ok"):
            print(key, "cached", done[key]["chars"])
            continue
        row = fetch(key, url)
        done[key] = row
        print(key, row["status"], row["chars"], row["error"][:80])
        time.sleep(0.5)
    MANIFEST.write_text(json.dumps(list(done.values()), ensure_ascii=False, indent=2), encoding="utf-8")
    print("manifest", MANIFEST)


if __name__ == "__main__":
    main()
