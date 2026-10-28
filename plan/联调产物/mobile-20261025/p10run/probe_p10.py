"""P9 现场取证探针：probe_mobile.py 的扩展版，新增
    --init-file    页面文档开始时注入的 JS（confirm 桩、计数器等）
    --action-file  导航完成后执行的 async JS（多步点击流程）
    --set-files    把 --files-dir 下的文件注入页面第一个 input[type=file]（模拟选择器结果）
    --download-dir 允许下载并捕获 Browser.downloadProgress，配合 --download-file 点击下载
    --wait-js      轮询等待条件表达式为真（研究完成、状态行出现等）
    --result-file  全部读数另存 UTF-8 文件（Windows 控制台 GBK，不依赖 stdout）

只读验收工装，不改动业务代码。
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
        left: Math.round(r.left), right: Math.round(r.right), w: Math.round(r.width)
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
        h: Math.round(r.height), w: Math.round(r.width)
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
      wmRoot: !!q('.wm-root'),
      legacyHeader: !!q('header.fixed'),
      heading: q('h1') ? (q('h1').innerText || '').slice(0, 40) : null
    },
    portalPresent: !!err,
    portalText: errText,
    overflowCulprits: over.slice(0, 12),
    smallTargets: small.slice(0, 12),
    smallTargetCount: small.length
  });
})()"""


CONFIRM_STUB_JS = """(() => {
  window.__confirmLog = [];
  window.__confirmReply = %REPLY%;
  window.confirm = (msg) => {
    window.__confirmLog.push(String(msg));
    return window.__confirmReply;
  };
  return true;
})()"""


def read_text(path: str) -> str:
    return Path(path).read_text(encoding="utf-8") if path else ""


def build_set_files_js(names: list[str], files_dir: str) -> str:
    payloads = []
    for name in names:
        raw = (Path(files_dir) / name).read_bytes()
        payloads.append(
            {"name": name, "b64": base64.b64encode(raw).decode("ascii"), "type": "text/plain"}
        )
    return (
        "(() => { const items = "
        + json.dumps(payloads)
        + "; const dt = new DataTransfer();"
        " for (const item of items) {"
        " const bin = atob(item.b64); const u8 = new Uint8Array(bin.length);"
        " for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);"
        " dt.items.add(new File([u8], item.name, { type: item.type })); }"
        " const input = document.querySelector('input[type=file]');"
        " if (!input) return 'NO_FILE_INPUT';"
        " input.files = dt.files;"
        " input.dispatchEvent(new Event('change', { bubbles: true }));"
        " return 'INJECTED ' + dt.files.length; })()"
    )


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", default="")
    parser.add_argument("--width", type=int, default=390)
    parser.add_argument("--height", type=int, default=844)
    parser.add_argument("--mobile", type=int, default=-1, help="1=移动仿真 0=桌面；缺省按宽度<768")
    parser.add_argument("--storage-file", default="")
    parser.add_argument("--init-file", default="")
    parser.add_argument("--action-file", default="")
    parser.add_argument("--action-wait", type=float, default=2.0)
    parser.add_argument("--wait-js", default="")
    parser.add_argument("--wait-timeout", type=float, default=30.0)
    parser.add_argument("--set-files", default="", help="逗号分隔的文件名（相对 --files-dir）")
    parser.add_argument("--files-dir", default="")
    parser.add_argument("--files-wait-js", default="")
    parser.add_argument("--files-wait-timeout", type=float, default=30.0)
    parser.add_argument("--download-dir", default="")
    parser.add_argument("--download-file", default="", help="触发下载的 JS 文件")
    parser.add_argument("--read-file", default="")
    parser.add_argument("--then-width", type=int, default=0)
    parser.add_argument("--then-height", type=int, default=844)
    parser.add_argument("--port", type=int, default=9344)
    parser.add_argument("--wait", type=float, default=2.0)
    parser.add_argument("--result-file", default="")
    parser.add_argument("--skip-probe", action="store_true")
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    mobile = args.mobile == 1 if args.mobile >= 0 else args.width < 768
    out_lines: list[str] = []

    def emit(text: str = "") -> None:
        out_lines.append(text)
        print(text)

    profile = tempfile.mkdtemp(prefix="wd-chrome-p9-")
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
    download_events: list[dict] = []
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
                        "Browser.downloadProgress",
                        "Browser.downloadWillBegin",
                    ):
                        if message["method"].startswith("Browser.download"):
                            download_events.append(
                                {
                                    "event": message["method"],
                                    "state": message["params"].get("state"),
                                    "file": message["params"].get("suggestedFilename")
                                    or message["params"].get("filePath"),
                                }
                            )
                            continue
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
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": args.width,
                    "height": args.height,
                    "deviceScaleFactor": 2,
                    "mobile": mobile,
                    "screenWidth": args.width,
                    "screenHeight": args.height,
                },
            )
            if mobile:
                await call("Network.setUserAgentOverride", {"userAgent": PHONE_UA})

            if args.init_file:
                await call("Page.addScriptToEvaluateOnNewDocument", {"source": read_text(args.init_file)})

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
                    {"expression": "document.readyState + '|' + (document.querySelector('h1,header,main,.wd-root,.wm-root') ? '1' : '0')", "returnByValue": True},
                )
                if str(ready.get("result", {}).get("value", "")).endswith("|1"):
                    break
            await asyncio.sleep(args.wait)

            if args.wait_js:
                deadline = time.time() + args.wait_timeout
                ok = False
                while time.time() < deadline:
                    value = await call(
                        "Runtime.evaluate",
                        {"expression": f"Boolean({args.wait_js})", "returnByValue": True},
                    )
                    if value.get("result", {}).get("value"):
                        ok = True
                        break
                    await asyncio.sleep(0.5)
                emit(f"=== WAIT {'MET' if ok else 'TIMEOUT'} === ({args.wait_timeout}s)")

            if args.action_file:
                acted = await call(
                    "Runtime.evaluate",
                    {
                        "expression": f"(async () => {{ const sleep = (ms) => new Promise(r => setTimeout(r, ms)); {read_text(args.action_file)} }})()",
                        "returnByValue": True,
                        "awaitPromise": True,
                    },
                )
                emit("=== ACTION RESULT ===")
                emit(str(acted.get("result", {}).get("value")) + (str(acted.get("exceptionDetails")) if acted.get("exceptionDetails") else ""))
                await asyncio.sleep(args.action_wait)

            if args.set_files:
                injected = await call(
                    "Runtime.evaluate",
                    {
                        "expression": build_set_files_js(
                            [n.strip() for n in args.set_files.split(",") if n.strip()],
                            args.files_dir,
                        ),
                        "returnByValue": True,
                    },
                )
                emit("=== SET FILES ===")
                emit(str(injected.get("result", {}).get("value")))
                if args.files_wait_js:
                    deadline = time.time() + args.files_wait_timeout
                    ok = False
                    while time.time() < deadline:
                        value = await call(
                            "Runtime.evaluate",
                            {"expression": f"Boolean({args.files_wait_js})", "returnByValue": True},
                        )
                        if value.get("result", {}).get("value"):
                            ok = True
                            break
                        await asyncio.sleep(0.5)
                    emit(f"=== FILES WAIT {'MET' if ok else 'TIMEOUT'} ===")

            if args.download_dir:
                await call(
                    "Browser.setDownloadBehavior",
                    {
                        "behavior": "allow",
                        "downloadPath": os.path.abspath(args.download_dir),
                        "eventsEnabled": True,
                    },
                )
                Path(args.download_dir).mkdir(parents=True, exist_ok=True)

            if args.download_file:
                clicked = await call(
                    "Runtime.evaluate",
                    {
                        "expression": f"(async () => {{ const sleep = (ms) => new Promise(r => setTimeout(r, ms)); {read_text(args.download_file)} }})()",
                        "returnByValue": True,
                        "awaitPromise": True,
                    },
                )
                emit("=== DOWNLOAD CLICK ===")
                emit(str(clicked.get("result", {}).get("value")) + (str(clicked.get("exceptionDetails")) if clicked.get("exceptionDetails") else ""))
                await asyncio.sleep(args.action_wait)

            if not args.skip_probe:
                probe = await call("Runtime.evaluate", {"expression": PROBE_JS, "returnByValue": True})
                emit("=== PROBE ===")
                emit(json.dumps(json.loads(probe["result"]["value"]), ensure_ascii=False, indent=1))

            if args.read_file:
                read = await call(
                    "Runtime.evaluate",
                    {"expression": f"(() => {{ {read_text(args.read_file)} }})()", "returnByValue": True},
                )
                emit("=== READ ===")
                emit(str(read.get("result", {}).get("value")))
                if read.get("exceptionDetails"):
                    emit("READ EXCEPTION: " + str(read["exceptionDetails"])[:500])

            if args.then_width:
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
                emit(f"=== PROBE AFTER FLIP -> {args.then_width} ===")
                emit(json.dumps(json.loads(flipped["result"]["value"]), ensure_ascii=False, indent=1))

            if args.download_dir:
                emit("=== DOWNLOAD EVENTS ===")
                for event in download_events:
                    emit(json.dumps(event, ensure_ascii=False))
                emit("=== DOWNLOAD DIR ===")
                for item in sorted(Path(args.download_dir).iterdir()):
                    emit(f"{item.name} {item.stat().st_size}")

            emit("=== CONSOLE (last 30) ===")
            for line in console[-30:]:
                emit("- " + line)
            emit(f"=== CONSOLE total {len(console)} ===")

            if args.out:
                shot = await call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
                out = Path(args.out)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(base64.b64decode(shot["data"]))
                emit(f"saved {out} ({out.stat().st_size} bytes, {args.width}x{args.height})")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)
        if args.result_file:
            Path(args.result_file).write_text("\n".join(out_lines), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
