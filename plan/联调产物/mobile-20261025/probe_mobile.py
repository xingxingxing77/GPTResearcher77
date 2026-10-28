"""手机视口现场取证：无头 Chrome + CDP，采集渲染分支、控制台异常与横向溢出元凶。

只读验收工装，不改动业务代码。用法：
    python probe_mobile.py --url http://127.0.0.1:3200/ --out <png> [--width 390 --height 844]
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


def http_json(url: str):
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.loads(response.read())


PROBE_JS = """(() => {
  const q = (sel) => document.querySelector(sel);
  const over = [];
  const vw = document.documentElement.clientWidth;
  document.querySelectorAll('body *').forEach((el) => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return;
    if (r.right > vw + 1 || r.left < -1) {
      const cs = getComputedStyle(el);
      over.push({
        tag: el.tagName.toLowerCase(),
        cls: (el.className || '').toString().slice(0, 90),
        left: Math.round(r.left), right: Math.round(r.right), w: Math.round(r.width),
        fs: cs.fontSize, pos: cs.position
      });
    }
  });
  const small = [];
  document.querySelectorAll('button, a, select, input, textarea').forEach((el) => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return;
    if (r.height < 40 || r.width < 40) {
      small.push({
        tag: el.tagName.toLowerCase(),
        label: (el.innerText || el.getAttribute('aria-label') || el.type || '').slice(0, 24).replace(/\\s+/g, ' '),
        h: Math.round(r.height), w: Math.round(r.width),
        fs: getComputedStyle(el).fontSize
      });
    }
  });
  const err = q('nextjs-portal');
  let errText = '';
  try { errText = err && err.shadowRoot ? (err.shadowRoot.textContent || '').slice(0, 300) : ''; } catch (e) { errText = 'no-shadow'; }
  return JSON.stringify({
    innerWidth: window.innerWidth,
    vw,
    scrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
    markers: {
      wdRoot: !!q('.wd-root'),
      wdSidebar: !!q('.wd-sidebar'),
      desktopHome: !!q('.wd-hero'),
      legacyHeader: !!q('header.fixed'),
      mobileHome: !!q('[data-mobile-probe]'),
      bodyClasses: document.body.className,
      bodyBg: getComputedStyle(document.body).backgroundColor,
      headerBg: q('header') ? getComputedStyle(q('header')).backgroundColor : null,
      heading: q('h1') ? (q('h1').innerText || '').slice(0, 40) : null
    },
    portalPresent: !!err,
    portalText: errText,
    overflowCulprits: over.slice(0, 12),
    smallTargets: small.slice(0, 12),
    smallTargetCount: small.length,
    viewportMeta: (q('meta[name=viewport]') || {}).content || null,
    themeColor: (q('meta[name=theme-color]') || {}).content || null
  });
})()"""


FLASH_INIT_JS = r"""(() => {
  // 记录两棵树在 DOM 中的出现与停留时长（DOM 存在 ≠ 已绘制，只用于量化水合校正窗口）
  window.__treeFlash = { desktopSeen: false, mobileSeen: false, desktopMs: 0, swaps: 0 };
  let desktopSince = null;
  const tick = () => {
    const hasDesktop = !!document.querySelector('.wd-root');
    const hasMobile = !!document.querySelector('header.fixed');
    if (hasDesktop) {
      window.__treeFlash.desktopSeen = true;
      if (desktopSince === null) desktopSince = performance.now();
    } else if (desktopSince !== null) {
      window.__treeFlash.desktopMs += performance.now() - desktopSince;
      window.__treeFlash.swaps += 1;
      desktopSince = null;
    }
    if (hasMobile) window.__treeFlash.mobileSeen = true;
  };
  const start = () => new MutationObserver(tick).observe(document.documentElement, { childList: true, subtree: true });
  if (document.documentElement) start();
  else document.addEventListener('DOMContentLoaded', start);
  window.__treeFlashReport = () => {
    if (desktopSince !== null) {
      window.__treeFlash.desktopMs += performance.now() - desktopSince;
      window.__treeFlash.swaps += 1;
      desktopSince = null;
    }
    return JSON.stringify({ ...window.__treeFlash, desktopMs: Math.round(window.__treeFlash.desktopMs) });
  };
})();"""


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", default="")
    parser.add_argument("--width", type=int, default=390)
    parser.add_argument("--height", type=int, default=844)
    parser.add_argument("--storage-file", default="")
    parser.add_argument("--wait", type=float, default=2.0)
    parser.add_argument("--action-js", default="")
    parser.add_argument("--read-js", default="")
    parser.add_argument("--action-wait", type=float, default=2.0)
    parser.add_argument("--port", type=int, default=9344)
    parser.add_argument("--then-width", type=int, default=0)
    parser.add_argument("--then-height", type=int, default=844)
    parser.add_argument("--flash-probe", action="store_true")
    args = parser.parse_args()

    # Windows 控制台默认 GBK，读数里的中文与 © 会直接抛 UnicodeEncodeError
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    profile = tempfile.mkdtemp(prefix="wd-chrome-mobile-")
    proc = subprocess.Popen(
        [
            CHROME,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            f"--remote-debugging-port={args.port}",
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
                http_json(f"http://127.0.0.1:{args.port}/json/version")
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("Chrome DevTools endpoint did not start")

        page = next(i for i in http_json(f"http://127.0.0.1:{args.port}/json/list") if i["type"] == "page")
        ws_url = page["webSocketDebuggerUrl"]

        async with connect(ws_url, max_size=64 * 1024 * 1024) as ws:
            counter = 0
            pending: dict[int, str] = {}

            async def call(method: str, params: dict | None = None):
                nonlocal counter
                counter += 1
                mid = counter
                pending[mid] = method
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
                        pending.pop(mid, None)
                        if "error" in message:
                            raise RuntimeError(f"{method}: {message['error']}")
                        return message.get("result", {})

            def simplify(message: dict) -> str:
                m = message["method"]
                if m == "Runtime.exceptionThrown":
                    d = message["params"]["exceptionDetails"]
                    text = d.get("exception", {}).get("description") or d.get("text")
                    return f"exception: {str(text)[:400]}"
                if m == "Runtime.consoleAPICalled":
                    p = message["params"]
                    parts = [str(a.get("value", a.get("description", "")))[:200] for a in p.get("args", [])]
                    return f"console.{p.get('type')}: {' '.join(parts)[:400]}"
                e = message["params"]["entry"]
                return f"log.{e.get('level')}: {str(e.get('text'))[:400]}"

            await call("Page.enable")
            await call("Runtime.enable")
            await call("Log.enable")
            await call(
                "Network.enable",
                {"maxTotalBufferSize": 5 * 1024 * 1024, "maxPostDataSize": 4096},
            )
            await call(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": args.width,
                    "height": args.height,
                    "deviceScaleFactor": 2,
                    "mobile": True,
                    "screenWidth": args.width,
                    "screenHeight": args.height,
                },
            )
            await call("Network.setUserAgentOverride", {"userAgent": PHONE_UA})
            if args.flash_probe:
                await call("Page.addScriptToEvaluateOnNewDocument", {"source": FLASH_INIT_JS})

            origin = f"{urllib.parse.urlsplit(args.url).scheme}://{urllib.parse.urlsplit(args.url).netloc}"
            if args.storage_file:
                await call("Page.navigate", {"url": origin})
                await asyncio.sleep(2.5)
                storage = json.loads(Path(args.storage_file).read_text(encoding="utf-8"))
                expression = (
                    "(() => { const items = %s;"
                    " for (const [key, value] of Object.entries(items)) {"
                    " localStorage.setItem(key, typeof value === 'string' ? value : JSON.stringify(value));"
                    " } return true; })()" % json.dumps(storage, ensure_ascii=False)
                )
                await call("Runtime.evaluate", {"expression": expression, "returnByValue": True})

            await call("Page.navigate", {"url": args.url})

            for _ in range(60):
                await asyncio.sleep(0.5)
                ready = await call(
                    "Runtime.evaluate",
                    {"expression": "document.readyState + '|' + (document.querySelector('h1,header,main,.wd-root') ? '1' : '0')", "returnByValue": True},
                )
                if str(ready.get("result", {}).get("value", "")).endswith("|1"):
                    break
            await asyncio.sleep(args.wait)

            if args.action_js:
                acted = await call("Runtime.evaluate", {"expression": args.action_js, "returnByValue": True})
                print("=== ACTION RESULT ===")
                print(acted.get("result", {}).get("value"), acted.get("exceptionDetails") or "")
                await asyncio.sleep(args.action_wait)

            probe = await call("Runtime.evaluate", {"expression": PROBE_JS, "returnByValue": True})
            print("=== PROBE ===")
            print(json.dumps(json.loads(probe["result"]["value"]), ensure_ascii=False, indent=1))

            if args.flash_probe:
                flash = await call(
                    "Runtime.evaluate",
                    {"expression": "window.__treeFlashReport ? window.__treeFlashReport() : 'unavailable'", "returnByValue": True},
                )
                print("=== TREE FLASH (DOM 存在时长，非绘制证明) ===")
                print(flash.get("result", {}).get("value"))

            if args.read_js:
                read = await call("Runtime.evaluate", {"expression": args.read_js, "returnByValue": True})
                print("=== READ ===")
                print(read.get("result", {}).get("value"))
                exc = read.get("exceptionDetails")
                if exc:
                    print("READ EXCEPTION:", str(exc)[:500])

            if args.then_width:
                # T02：同一页面内来回翻转宽度带，正是崩溃复现路径
                console.clear()
                await call(
                    "Emulation.setDeviceMetricsOverride",
                    {
                        "width": args.then_width,
                        "height": args.then_height,
                        "deviceScaleFactor": 2,
                        "mobile": args.then_width < 768,
                        "screenWidth": args.then_width,
                        "screenHeight": args.then_height,
                    },
                )
                await asyncio.sleep(args.action_wait)
                flipped = await call("Runtime.evaluate", {"expression": PROBE_JS, "returnByValue": True})
                print("=== PROBE AFTER FLIP -> %d ===" % args.then_width)
                print(json.dumps(json.loads(flipped["result"]["value"]), ensure_ascii=False, indent=1))
                print("=== CONSOLE AFTER FLIP ===")
                for line in console:
                    print("-", line)

            print("=== CONSOLE (last 25) ===")
            for line in console[-25:]:
                print("-", line)
            print(f"=== CONSOLE total {len(console)} ===")

            if args.out:
                shot = await call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
                out = Path(args.out)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(base64.b64decode(shot["data"]))
                print(f"saved {out} ({out.stat().st_size} bytes, {args.width}x{args.height})")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
