# -*- coding: utf-8 -*-
"""plan/27 §1.3 质量门槛：逐条核对 quote 与 URL 是否对得上。

对 themes/*.json 里 status=有数据 的每条：
  抓取 URL（浏览器 UA、跟随跳转），去标签后规范化空白/引号/破折号；
  1) 全文包含规范化 quote → quote_match
  2) 否则计算 quote 的 8 字滑窗覆盖率，≥0.85 → quote_fuzzy_match（页面有换行/标签切分）
  3) 抓取成功但都对不上 → quote_not_found
  4) 抓取失败 → fetch_error（记录状态码）
页面文本缓存到 .tmp/expansion_v8_pages/<sha>.txt，供口径冲突人工核对。
输出 expansion_v8/quote_verification.json
"""
import hashlib
import html
import io
import json
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
import httpx

ROOT = Path(r"E:\GPT Researcher")
THEMES = ROOT / "outputs/memory_eval_v4/expansion_v8/themes"
PAGES = ROOT / ".tmp/expansion_v8_pages"
OUT = ROOT / "outputs/memory_eval_v4/expansion_v8/quote_verification.json"
PAGES.mkdir(parents=True, exist_ok=True)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def norm(s):
    s = html.unescape(s or "")
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u2014", "-").replace("\u2013", "-").replace("\u00a0", " ")
    s = re.sub(r"\s+", "", s)
    return s.lower()


def strip_html(raw):
    raw = re.sub(r"(?is)<script.*?</script>|<style.*?</style>|<noscript.*?</noscript>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return html.unescape(raw)


def coverage(quote, text, n=8):
    q = norm(quote)
    if len(q) < n:
        return 1.0 if q in norm(text) else 0.0
    grams = {q[i:i + n] for i in range(len(q) - n + 1)}
    if not grams:
        return 0.0
    t = norm(text)
    hit = sum(1 for g in grams if g in t)
    return hit / len(grams)


def fetch(url):
    try:
        with httpx.Client(trust_env=False, follow_redirects=True, timeout=45.0,
                          headers={"User-Agent": UA, "Accept-Language": "en,zh-CN;q=0.8"}) as c:
            r = c.get(url)
    except Exception as ex:
        first_err = f"{type(ex).__name__}: {str(ex)[:120]}"
        # curl 兜底（部分站点对 httpx TLS 指纹直接断开）
        try:
            import subprocess
            p = subprocess.run(["curl", "-s", "-L", "--max-time", "45", "-A", UA, url],
                               capture_output=True, timeout=60)
            if p.returncode == 0 and p.stdout:
                return 200, p.stdout.decode("utf-8", "replace")
        except Exception:
            pass
        return None, first_err
    return r.status_code, r.text


def main():
    report = {"note": "quote/URL 核对：quote_match=原文逐字命中；quote_fuzzy_match=8字滑窗覆盖≥0.85；quote_not_found=页面抓到但找不到；fetch_error=抓取失败。", "themes": {}}
    for f in sorted(THEMES.glob("*.json")):
        theme = f.stem
        items = json.loads(f.read_text(encoding="utf-8"))
        rows = []
        for i, it in enumerate(items, 1):
            if str(it.get("status", "")).strip() == "无数据":
                rows.append({"index": i, "fact_need": it.get("fact_need", "")[:60], "status": "no_data"})
                continue
            url = str(it.get("url") or "").strip()
            quote = str(it.get("quote") or "")
            code, body = fetch(url)
            if code is None or code >= 400:
                rows.append({"index": i, "fact_need": it.get("fact_need", "")[:60], "status": "fetch_error",
                             "url": url, "http": code, "detail": (body if isinstance(body, str) else "")[:120]})
                print(f"[fetch_error] {theme}#{i} {code} {url[:70]}")
                continue
            out = PAGES / (hashlib.sha1(url.encode("utf-8")).hexdigest() + ".txt")
            text = strip_html(body)
            out.write_text(text, encoding="utf-8")
            if norm(quote) and norm(quote) in norm(text):
                status = "quote_match"
            else:
                cov = coverage(quote, text)
                status = "quote_fuzzy_match" if cov >= 0.85 else "quote_not_found"
                if status == "quote_not_found":
                    print(f"[not_found] {theme}#{i} cov={cov:.2f} {url[:70]}")
                    rows.append({"index": i, "fact_need": it.get("fact_need", "")[:60], "status": status,
                                 "url": url, "http": code, "coverage": round(cov, 3),
                                 "quote_head": quote[:80], "page_cache": str(out)})
                    continue
                rows.append({"index": i, "fact_need": it.get("fact_need", "")[:60], "status": status,
                             "url": url, "http": code, "coverage": round(cov, 3), "page_cache": str(out)})
                continue
            rows.append({"index": i, "fact_need": it.get("fact_need", "")[:60], "status": status,
                         "url": url, "http": code, "page_cache": str(out)})
        counts = {}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        report["themes"][theme] = {"counts": counts, "rows": rows}
        print(f"[{theme}] {counts}")
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[done] -> {OUT}")


if __name__ == "__main__":
    main()
