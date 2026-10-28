"""用无头 Chrome + CDP 截取指定视口的真实页面截图。

仅用于本地验收。支持在目标 origin 预置 localStorage，再导航到目标 URL。
"""

import argparse
import asyncio
import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

from websockets.asyncio.client import connect

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def http_json(url: str, method: str = "GET"):
    request = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--storage-file", default="")
    parser.add_argument("--wait", type=float, default=1.5)
    parser.add_argument("--action-js", default="")
    parser.add_argument("--action-wait", type=float, default=2.0)
    parser.add_argument("--port", type=int, default=9333)
    args = parser.parse_args()

    profile = tempfile.mkdtemp(prefix="wd-chrome-")
    proc = subprocess.Popen(
        [
            CHROME,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--hide-scrollbars",
            f"--remote-debugging-port={args.port}",
            f"--user-data-dir={profile}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        version_url = f"http://127.0.0.1:{args.port}/json/version"
        for _ in range(80):
            try:
                http_json(version_url)
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("Chrome DevTools endpoint did not start")

        targets = http_json(f"http://127.0.0.1:{args.port}/json/list")
        page = next(item for item in targets if item["type"] == "page")

        async with connect(page["webSocketDebuggerUrl"], max_size=64 * 1024 * 1024) as ws:
            counter = 0

            async def call(method: str, params: dict | None = None):
                nonlocal counter
                counter += 1
                message_id = counter
                await ws.send(json.dumps({"id": message_id, "method": method, "params": params or {}}))
                while True:
                    message = json.loads(await ws.recv())
                    if message.get("id") == message_id:
                        if "error" in message:
                            raise RuntimeError(f"{method}: {message['error']}")
                        return message.get("result", {})

            await call("Page.enable")
            await call("Runtime.enable")
            await call(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": args.width,
                    "height": args.height,
                    "deviceScaleFactor": 1,
                    "mobile": False,
                },
            )

            if args.storage_file:
                origin = f"{urllib.parse.urlsplit(args.url).scheme}://{urllib.parse.urlsplit(args.url).netloc}"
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

            for _ in range(120):
                await asyncio.sleep(0.5)
                result = await call(
                    "Runtime.evaluate",
                    {
                        "expression": "document.readyState + '|' + (document.querySelector('.wd-root') ? '1' : '0')",
                        "returnByValue": True,
                    },
                )
                if str(result.get("result", {}).get("value", "")).endswith("|1"):
                    break
            await asyncio.sleep(args.wait)

            if args.action_js:
                await call("Runtime.evaluate", {"expression": args.action_js, "returnByValue": True})
                await asyncio.sleep(args.action_wait)

            metrics = await call(
                "Runtime.evaluate",
                {
                    "expression": "JSON.stringify({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth, bodyScrollWidth: document.body.scrollWidth})",
                    "returnByValue": True,
                },
            )
            print("metrics", metrics.get("result", {}).get("value"))

            shot = await call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
            output = Path(args.out)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(base64.b64decode(shot["data"]))
            print(f"saved {output} ({output.stat().st_size} bytes, {args.width}x{args.height})")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
