"""P9 收口巡检：生产构建下 360/390/414 与 1024/1440/1920 逐宽度复测。

每宽度两页（首页 + 报告页），量四件事：
  1) 页面横向溢出（scrollWidth vs clientWidth，越界元素清单）
  2) 触摸目标 <40px 计数（移动带要求 0；桌面带仅记录，不作判据）
  3) 对比度：可见文本沿祖先链合成实际背景，WCAG 比值，正文 4.5:1 / 大字 3:1
  4) 控制台异常计数（过滤既有无害告警：workbox localhost、apple meta 弃用、React DevTools 提示）

用法：python sweep_p9.py --base http://127.0.0.1:3200 --result-file sweep-result.txt
"""

import argparse
import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

from websockets.asyncio.client import connect

CHROME = os.environ.get("CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
PHONE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)

BENIGN = ("Ignoring Event: localhost", "apple-mobile-web-app-capable", "React DevTools")

SWEEP_JS = """(() => {
  const parseColor = (value) => {
    if (!value || value === 'transparent') return { r: 0, g: 0, b: 0, a: 0 };
    const m = value.match(/rgba?\\(([^)]+)\\)/);
    if (!m) return null;
    const parts = m[1].split(',').map((x) => parseFloat(x));
    return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 };
  };
  const channel = (c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  };
  const luminance = (c) => 0.2126 * channel(c.r) + 0.7152 * channel(c.g) + 0.0722 * channel(c.b);
  const ratio = (a, b) => {
    const la = luminance(a), lb = luminance(b);
    const lighter = Math.max(la, lb), darker = Math.min(la, lb);
    return (lighter + 0.05) / (darker + 0.05);
  };
  const over = (c, bg) => ({
    r: Math.round(c.r * c.a + bg.r * (1 - c.a)),
    g: Math.round(c.g * c.a + bg.g * (1 - c.a)),
    b: Math.round(c.b * c.a + bg.b * (1 - c.a)),
    a: 1
  });
  const stackBackground = (el) => {
    const layers = [];
    let node = el;
    while (node && node.nodeType === 1) {
      const cs = getComputedStyle(node);
      const c = parseColor(cs.backgroundColor);
      if (c && c.a > 0) layers.push(c);
      if (c && c.a >= 1) break;
      if (cs.backgroundImage && cs.backgroundImage !== 'none') layers.push('IMAGE');
      node = node.parentElement;
    }
    const bodyC = parseColor(getComputedStyle(document.body).backgroundColor);
    if (!bodyC || bodyC.a === 0) layers.push({ r: 255, g: 255, b: 255, a: 1 }); else layers.push(bodyC);
    if (layers.includes('IMAGE')) return 'IMAGE';
    let current = layers.pop();
    current = { ...current, a: current.a === undefined ? 1 : current.a };
    while (layers.length) {
      const next = layers.pop();
      current = over({ ...next }, current);
    }
    return current;
  };
  const vw = document.documentElement.clientWidth;
  const inInnerScroller = (el) => {
    let node = el.parentElement;
    while (node && node !== document.body) {
      const cs = getComputedStyle(node);
      if ((cs.overflowX === 'auto' || cs.overflowX === 'scroll')) {
        const r = node.getBoundingClientRect();
        if (r.left >= -1 && r.right <= vw + 1) return true;
      }
      node = node.parentElement;
    }
    return false;
  };
  const overflows = [];
  document.querySelectorAll('body *').forEach((el) => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return;
    if (r.right > vw + 1 || r.left < -1) {
      if (inInnerScroller(el)) return;
      overflows.push({ tag: el.tagName.toLowerCase(), cls: (el.className || '').toString().slice(0, 80), left: Math.round(r.left), right: Math.round(r.right) });
    }
  });
  const small = [];
  document.querySelectorAll('button, a, select, input, textarea').forEach((el) => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return;
    if (r.height < 40 || r.width < 40) {
      small.push({ tag: el.tagName.toLowerCase(), label: (el.innerText || el.getAttribute('aria-label') || el.type || '').slice(0, 20).replace(/\\s+/g, ' '), h: Math.round(r.height), w: Math.round(r.width) });
    }
  });
  const badContrast = [];
  const seen = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
  while (walker.nextNode()) {
    const el = walker.currentNode;
    if (el.closest('nextjs-portal')) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) continue;
    const hasText = Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent.trim().length > 0);
    if (!hasText) continue;
    const ariaDisabled = el.getAttribute('aria-disabled') === 'true' || el.disabled === true;
    const fgRaw = parseColor(cs.color);
    if (!fgRaw || fgRaw.a === 0) continue;
    const bg = stackBackground(el);
    if (bg === 'IMAGE') { badContrast.push({ el: el.tagName + '.' + (el.className || '').toString().slice(0, 30), ratio: 'IMAGE_BG_SKIPPED' }); continue; }
    const fg = fgRaw.a >= 1 ? fgRaw : over(fgRaw, bg);
    const px = parseFloat(cs.fontSize);
    const bold = parseInt(cs.fontWeight, 10) >= 700;
    const large = px >= 24 || (px >= 18.66 && bold);
    const need = large ? 3 : 4.5;
    const r = ratio(fg, bg);
    if (r < need && !ariaDisabled) {
      const key = el.tagName + '|' + (el.textContent || '').trim().slice(0, 24) + '|' + Math.round(r * 100);
      if (!seen.has(key)) {
        seen.add(key);
        badContrast.push({ el: el.tagName.toLowerCase() + '.' + (el.className || '').toString().slice(0, 40), text: (el.textContent || '').trim().slice(0, 24), px, need, ratio: Math.round(r * 100) / 100 });
      }
    }
  }
  const err = document.querySelector('nextjs-portal');
  let portalText = '';
  try { portalText = err && err.shadowRoot ? (err.shadowRoot.textContent || '').slice(0, 200) : ''; } catch (e) { portalText = 'no-shadow'; }
  return JSON.stringify({
    innerWidth: window.innerWidth,
    vw,
    scrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
    overflowCulprits: overflows.slice(0, 10),
    smallTargetCount: small.length,
    smallTargets: small.slice(0, 10),
    contrastIssues: badContrast.slice(0, 12),
    contrastIssueCount: badContrast.length,
    wmRoot: !!document.querySelector('.wm-root'),
    wdRoot: !!document.querySelector('.wd-root'),
    portalPresent: !!err,
    portalText,
    h1: document.querySelector('h1') ? (document.querySelector('h1').innerText || '').slice(0, 40) : null
  });
})()"""


def http_json(url: str):
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.loads(response.read())


async def probe_once(url: str, width: int, height: int, storage: dict, port: int, out: str) -> tuple[str, list[str]]:
    profile = tempfile.mkdtemp(prefix="wd-sweep-")
    proc = subprocess.Popen(
        [
            CHROME,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    console: list[str] = []
    try:
        for _ in range(80):
            try:
                http_json(f"http://127.0.0.1:{port}/json/version")
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("Chrome DevTools endpoint did not start")
        page = next(i for i in http_json(f"http://127.0.0.1:{port}/json/list") if i["type"] == "page")
        async with connect(page["webSocketDebuggerUrl"], max_size=64 * 1024 * 1024) as ws:
            counter = 0

            async def call(method: str, params: dict | None = None):
                nonlocal counter
                counter += 1
                mid = counter
                await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
                while True:
                    message = json.loads(await ws.recv())
                    if "method" in message and message["method"] in (
                        "Runtime.consoleAPICalled",
                        "Runtime.exceptionThrown",
                        "Log.entryAdded",
                    ):
                        console.append(simplify(message))
                        continue
                    if message.get("id") == mid:
                        if "error" in message:
                            raise RuntimeError(f"{method}: {message['error']}")
                        return message.get("result", {})

            def simplify(message: dict) -> str:
                m = message["method"]
                if m == "Runtime.exceptionThrown":
                    d = message["params"]["exceptionDetails"]
                    text = d.get("exception", {}).get("description") or d.get("text")
                    return f"exception: {str(text)[:300]}"
                if m == "Runtime.consoleAPICalled":
                    p = message["params"]
                    parts = [str(a.get("value", a.get("description", "")))[:200] for a in p.get("args", [])]
                    return f"console.{p.get('type')}: {' '.join(parts)[:300]}"
                e = message["params"]["entry"]
                return f"log.{e.get('level')}: {str(e.get('text'))[:300]}"

            await call("Page.enable")
            await call("Runtime.enable")
            await call("Log.enable")
            await call(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": width,
                    "height": height,
                    "deviceScaleFactor": 2,
                    "mobile": width < 768,
                    "screenWidth": width,
                    "screenHeight": height,
                },
            )
            if width < 768:
                await call("Network.setUserAgentOverride", {"userAgent": PHONE_UA})

            origin = f"{urllib.parse.urlsplit(url).scheme}://{urllib.parse.urlsplit(url).netloc}"
            if storage:
                await call("Page.navigate", {"url": origin})
                await asyncio.sleep(2.5)
                expression = (
                    "(() => { const items = %s;"
                    " for (const [key, value] of Object.entries(items)) {"
                    " localStorage.setItem(key, typeof value === 'string' ? value : JSON.stringify(value));"
                    " } return true; })()" % json.dumps(storage, ensure_ascii=False)
                )
                await call("Runtime.evaluate", {"expression": expression, "returnByValue": True})

            await call("Page.navigate", {"url": url})
            for _ in range(60):
                await asyncio.sleep(0.5)
                ready = await call(
                    "Runtime.evaluate",
                    {"expression": "document.readyState + '|' + (document.querySelector('h1,header,main,.wd-root,.wm-root') ? '1' : '0')", "returnByValue": True},
                )
                if str(ready.get("result", {}).get("value", "")).endswith("|1"):
                    break
            await asyncio.sleep(2.5)

            probe = await call("Runtime.evaluate", {"expression": SWEEP_JS, "returnByValue": True})
            result = json.loads(probe["result"]["value"])
            if out:
                shot = await call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
                target = Path(out)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(base64.b64decode(shot["data"]))
            real_console = [line for line in console if not any(b in line for b in BENIGN)]
            return result, real_console
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:3200")
    parser.add_argument("--report-id", default="")
    parser.add_argument("--storage-file", default="")
    parser.add_argument("--result-file", default="sweep-result.txt")
    parser.add_argument("--shot-prefix", default="shots/sweep")
    parser.add_argument("--port-base", type=int, default=9360)
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    storage = json.loads(Path(args.storage_file).read_text(encoding="utf-8")) if args.storage_file else {}
    widths = [tuple(int(x) for x in item.split("x")) for item in os.getenv("SWEEP_WIDTHS", "360x740,390x844,414x896,1024x768,1440x900,1920x1080").split(",")]
    pages = [("home", f"{args.base}/")]
    if args.report_id:
        pages.append(("report", f"{args.base}/research/{args.report_id}"))

    lines: list[str] = []
    failures: list[str] = []
    port = args.port_base
    for width, height in widths:
        for page_name, page_url in pages:
            port += 1
            result, console = await probe_once(
                page_url,
                width,
                height,
                storage,
                port,
                f"{args.shot_prefix}-{page_name}-{width}x{height}.png",
            )
            mobile_band = width < 768
            overflow_bad = result["scrollWidth"] > result["vw"] or result["overflowCulprits"]
            small_bad = mobile_band and result["smallTargetCount"] > 0
            contrast_bad = [c for c in result["contrastIssues"] if c.get("ratio") != "IMAGE_BG_SKIPPED"]
            console_bad = [c for c in console if "exception" in c or "console.error" in c]
            verdict = "PASS" if not (overflow_bad or small_bad or contrast_bad or console_bad or result["portalPresent"]) else "FAIL"
            lines.append(
                f"[{verdict}] {width}x{height} {page_name}: vw={result['vw']} scrollWidth={result['scrollWidth']} "
                f"overflow={len(result['overflowCulprits'])} smallTargets={result['smallTargetCount']} "
                f"contrastIssues={len(contrast_bad)} consoleBad={len(console_bad)} portal={result['portalPresent']} "
                f"wmRoot={result['wmRoot']} wdRoot={result['wdRoot']} h1={result['h1']!r}"
            )
            if verdict == "FAIL":
                failures.append(lines[-1])
                for culprit in result["overflowCulprits"][:5]:
                    lines.append(f"    overflow: {json.dumps(culprit, ensure_ascii=False)}")
                for item in result["smallTargets"][:5]:
                    lines.append(f"    small: {json.dumps(item, ensure_ascii=False)}")
                for item in contrast_bad[:8]:
                    lines.append(f"    contrast: {json.dumps(item, ensure_ascii=False)}")
                for line in console_bad[:5]:
                    lines.append(f"    console: {line}")
            for item in result["contrastIssues"]:
                if item.get("ratio") == "IMAGE_BG_SKIPPED":
                    lines.append(f"    [info] 图片背景跳过: {json.dumps(item, ensure_ascii=False)}")
    lines.append("")
    lines.append(f"SWEEP {'ALL PASS' if not failures else 'FAILURES: ' + str(len(failures))}")
    Path(args.result_file).write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
