# -*- coding: utf-8 -*-
"""plan/96 浏览器端到端验收：真实后端 + Next.js 页面 + 本地资料袋服务（PE02）。

步骤：普通新建研究(PE02) -> 首页报告区“同会话继续研究” -> 打开 /research/{id} 重开报告
再“同会话继续研究” -> 校验每轮请求/报告字段/复用快照，保存截图、网络事件、HAR。
支持 --probe-only：只启动服务、打开首页、展开/关闭弹窗并检查元素，不发起付费研究。
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import shutil
import tarfile
import subprocess
import shutil
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
CLEAN_RUNTIME = WORK / "clean_runtime"
PYTHON = str(ROOT / ".venv" / "Scripts" / "python.exe")
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")
NEXT_BIN = ROOT / "frontend" / "nextjs" / "node_modules" / "next" / "dist" / "bin" / "next"
INIT_SCRIPT = HERE / "browser_init.js"
_AB_WIN = Path(
    "C:/Users/LUBIYUE/AppData/Roaming/fnm/node-versions/v22.23.2/installation/node_modules/"
    "agent-browser/bin/agent-browser-win32-x64.exe"
)
AGENT_BROWSER = str(_AB_WIN) if _AB_WIN.is_file() else (shutil.which("agent-browser") or "agent-browser")

BACKEND_PORT = 8100
FRONTEND_PORT = 3100
DOSSIER_PORT = 8790
SESSION = "plan96"
TASK_ID = "PE02"

EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
TASK = EXPECTATIONS["task"]


def load_env() -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(values)
    return env


def build_backend_env(base: dict[str, str]) -> dict[str, str]:
    model = (base.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
    env = dict(base)
    env.update(
        {
            "OPENAI_BASE_URL": (base.get("OPENCODE_BASE_URL") or "").strip().rstrip("/"),
            "OPENAI_API_KEY": (base.get("OPENCODE_API_KEY") or "").strip(),
            "FAST_LLM": f"openai:{model}",
            "SMART_LLM": f"openai:{model}",
            "STRATEGIC_LLM": f"openai:{model}",
            "FAST_TOKEN_LIMIT": "65536",
            "SMART_TOKEN_LIMIT": "65536",
            "STRATEGIC_TOKEN_LIMIT": "65536",
            "LLM_KWARGS": json.dumps(
                {
                    "max_tokens": 65536,
                    "default_headers": {
                        "x-opencode-session": "gpt-researcher-plan96",
                        "User-Agent": "gpt-researcher/plan96",
                    },
                },
                ensure_ascii=False,
            ),
            "EMBEDDING": "ollama:bge-m3",
            "RETRIEVER": "custom",
            "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{DOSSIER_PORT}/search",
            "RETRIEVER_ARG_TASK": TASK_ID,
            "MEMORY_ENABLED": "false",
            "MAX_ITERATIONS": "3",
            "CURATE_SOURCES": "false",
            "NO_PROXY": "localhost,127.0.0.1,::1",
            "CORS_ALLOW_ORIGINS": f"http://127.0.0.1:{FRONTEND_PORT},http://localhost:{FRONTEND_PORT}",
            "REPORT_STORE_PATH": str(WORK / "reports.json"),
            "TASK_MEMORY_STORE_PATH": str(WORK / "task_memory.json"),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def build_frontend_env(base: dict[str, str]) -> dict[str, str]:
    env = dict(base)
    env.update(
        {
            "PORT": str(FRONTEND_PORT),
            "NEXT_PUBLIC_GPTR_API_URL": f"http://127.0.0.1:{BACKEND_PORT}",
            "GPTR_INTERNAL_BACKEND_URL": f"http://127.0.0.1:{BACKEND_PORT}",
            "NEXT_TELEMETRY_DISABLED": "1",
            "NO_PROXY": "localhost,127.0.0.1,::1",
        }
    )
    return env


def wait_http(url: str, timeout_s: int) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=5, trust_env=False)
            if response.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(1.5)
    return False


def ensure_ollama(env: dict[str, str]):
    if wait_http("http://127.0.0.1:11434/api/tags", 3):
        return None
    log = open(WORK / "ollama_serve.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(OLLAMA_EXE), "serve"], cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT
    )
    if not wait_http("http://127.0.0.1:11434/api/tags", 120):
        stop_proc(proc)
        raise RuntimeError("ollama not ready")
    return proc


def start_dossier(env: dict[str, str]):
    (WORK / "dossier").mkdir(parents=True, exist_ok=True)
    log = open(WORK / "dossier_server.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON,
            str(HERE / "p140_b_dossier_server.py"),
            "--frozen",
            str(FROZEN),
            "--work",
            str(WORK / "dossier"),
            "--port",
            str(DOSSIER_PORT),
        ],
        cwd=str(ROOT),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    if not wait_http(f"http://127.0.0.1:{DOSSIER_PORT}/healthz", 60):
        stop_proc(proc)
        raise RuntimeError("dossier server not ready")
    return proc


def prepare_clean_backend() -> str:
    """用 HEAD 的 gpt_researcher/backend 加本轮工作区 app.py 组成独立运行目录。

    并行会话正在修改 gpt_researcher，隔离运行目录避免读到未完成的中间态；
    计划 96 不改 gpt_researcher，验收对象是 HEAD 产品代码 + 本轮 app.py 字段透传。
    """
    if CLEAN_RUNTIME.exists():
        shutil.rmtree(CLEAN_RUNTIME)
    CLEAN_RUNTIME.mkdir(parents=True)
    archive = subprocess.run(
        ["git", "archive", "HEAD", "gpt_researcher", "backend"],
        cwd=str(ROOT),
        check=True,
        capture_output=True,
    )
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tf:
        tf.extractall(CLEAN_RUNTIME)
    shutil.copy2(
        ROOT / "backend" / "server" / "app.py",
        CLEAN_RUNTIME / "backend" / "server" / "app.py",
    )
    (CLEAN_RUNTIME / "frontend" / "static").mkdir(parents=True, exist_ok=True)
    (CLEAN_RUNTIME / "outputs").mkdir(parents=True, exist_ok=True)
    base_commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(ROOT), check=True, capture_output=True, text=True
    ).stdout.strip()
    return base_commit


def start_backend(env: dict[str, str]):
    backend_env = build_backend_env(env)
    backend_env["PYTHONPATH"] = str(CLEAN_RUNTIME)
    log = open(WORK / "backend.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON,
            "-m",
            "uvicorn",
            "backend.server.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(BACKEND_PORT),
        ],
        cwd=str(CLEAN_RUNTIME),
        env=backend_env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    if not wait_http(f"http://127.0.0.1:{BACKEND_PORT}/healthz", 90):
        stop_proc(proc)
        raise RuntimeError("backend not ready")
    return proc


def start_frontend(env: dict[str, str]):
    node = "node"
    frontend_env = build_frontend_env(env)
    log = open(WORK / "frontend.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [node, str(NEXT_BIN), "dev", "-p", str(FRONTEND_PORT)],
        cwd=str(ROOT / "frontend" / "nextjs"),
        env=frontend_env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    if not wait_http(f"http://127.0.0.1:{FRONTEND_PORT}/", 150):
        stop_proc(proc)
        raise RuntimeError("frontend not ready")
    return proc


def stop_proc(proc) -> None:
    if proc is None:
        return
    try:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
    except Exception:
        pass


def run_ab(args: list[str], *, input_text: str | None = None, timeout: int = 60) -> str:
    """调用 agent-browser；stdout 落临时文件，避免常驻进程继承管道导致父进程等 EOF。"""
    cmd = [AGENT_BROWSER, "--session", SESSION, *args]
    with tempfile.TemporaryFile(mode="w+b") as out:
        proc = subprocess.run(
            cmd,
            input=(input_text.encode("utf-8") if input_text is not None else None),
            stdout=out,
            stderr=subprocess.STDOUT,
            cwd=str(ROOT),
            timeout=timeout,
        )
        out.seek(0)
        text = out.read().decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"agent-browser {' '.join(args[:2])} failed rc={proc.returncode}: {text[-1000:]}")
    return text.strip()


def ab_json(args: list[str], *, input_text: str | None = None, timeout: int = 60) -> Any:
    out = run_ab([*args, "--json"], input_text=input_text, timeout=timeout)
    for line in reversed(out.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
            if isinstance(payload, dict):
                if payload.get("success") is False:
                    raise RuntimeError(f"agent-browser json error: {payload.get('error')}")
                return payload.get("data", {}).get("result") if isinstance(payload.get("data"), dict) else payload
            return payload
        except json.JSONDecodeError:
            continue
    raise RuntimeError(f"cannot parse agent-browser json output: {out[-800:]}")


def eval_value(js: str, timeout: int = 60) -> Any:
    return ab_json(["eval", "--stdin"], input_text=js, timeout=timeout)


def wait_until(condition_js: str, timeout_s: int, label: str, interval_s: float = 3.0) -> None:
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        try:
            result = eval_value(f"Boolean({condition_js})")
            if result is True:
                return
            last = result
        except Exception as exc:
            last = f"error: {exc}"
        time.sleep(interval_s)
    raise TimeoutError(f"wait {label} timeout after {timeout_s}s; last={last}")


def backend_report(report_id: str) -> dict[str, Any] | None:
    try:
        response = httpx.get(
            f"http://127.0.0.1:{BACKEND_PORT}/api/reports/{report_id}", timeout=10, trust_env=False
        )
        if response.status_code == 200:
            return response.json().get("report")
    except Exception:
        pass
    return None


def load_task_snapshots() -> dict[str, Any]:
    path = WORK / "task_memory.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_snapshot(report_id: str, turn: int) -> dict[str, Any]:
    snapshots = load_task_snapshots()
    snapshot = snapshots.get(report_id) or {}
    (HERE / f"turn{turn}_snapshot.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return snapshot


def dump_events() -> list[dict[str, Any]]:
    raw = eval_value("window.__plan96Dump ? window.__plan96Dump() : '[]'")
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except Exception:
            return []
    return raw if isinstance(raw, list) else []


def start_payloads(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payloads = []
    for event in events:
        if event.get("kind") != "ws_send":
            continue
        data = str(event.get("data") or "")
        if not data.startswith("start "):
            continue
        try:
            payloads.append(json.loads(data[len("start ") :]))
        except Exception:
            payloads.append({"raw": data})
    return payloads


def history_items() -> list[dict[str, Any]]:
    result = eval_value("JSON.parse(localStorage.getItem('researchHistory') || '[]')")
    return result if isinstance(result, list) else []


def fill_and_click_start(query: str) -> None:
    run_ab(["fill", 'textarea[aria-label="研究问题"]', query], timeout=60)
    eval_value("document.querySelector('button.wd-start').click(); true")


def click_button_by_text(label: str) -> None:
    ok = eval_value(
        "(() => { const b = Array.from(document.querySelectorAll('button')).find("
        f"x => x.textContent.trim() === {json.dumps(label)}); if (!b) return false; b.click(); return true; }})()"
    )
    if ok is not True:
        raise RuntimeError(f"button not found: {label}")


def wait_report_ready(min_count: int, timeout_s: int, label: str) -> None:
    wait_until(
        "JSON.parse(localStorage.getItem('researchHistory') || '[]').length >= "
        f"{min_count} && Array.from(document.querySelectorAll('button')).some("
        "b => b.textContent.trim() === '同会话继续研究')",
        timeout_s,
        label,
        interval_s=4.0,
    )


def continue_from_current_page(question: str, path_condition: str, expected_count: int, label: str) -> None:
    click_button_by_text("同会话继续研究")
    wait_until("document.querySelector('textarea[aria-label=\"同会话继续研究问题\"]') !== null", 30, label + "-dialog")
    run_ab(["fill", 'textarea[aria-label="同会话继续研究问题"]', question], timeout=60)
    click_button_by_text("开始继续研究")
    wait_until(path_condition, 60, label + "-route")
    wait_report_ready(expected_count, 900, label)


def screenshot(name: str) -> None:
    try:
        run_ab(["screenshot", str(HERE / name), "--full"], timeout=90)
    except Exception as exc:
        (HERE / f"{name}.error.txt").write_text(str(exc), encoding="utf-8")


def compact_item(item: dict[str, Any] | None) -> dict[str, Any]:
    if not item:
        return {}
    return {
        "id": item.get("id"),
        "question": item.get("question"),
        "answer_chars": len(str(item.get("answer") or "")),
        "answer_preview": str(item.get("answer") or "")[:300],
        "timestamp": item.get("timestamp"),
        "report_type": item.get("report_type"),
        "session_id": item.get("session_id"),
        "parent_research_id": item.get("parent_research_id"),
    }


def report_fields(report: dict[str, Any] | None) -> dict[str, Any]:
    if not report:
        return {}
    return {
        "id": report.get("id"),
        "session_id": report.get("session_id"),
        "parent_research_id": report.get("parent_research_id"),
        "report_type": report.get("report_type"),
        "answer_chars": len(str(report.get("answer") or "")),
        "chat_messages": len(report.get("chatMessages") or []),
    }


def ordinary_chat(report_id: str, report_text: str, question: str) -> dict[str, Any]:
    started = time.time()
    try:
        response = httpx.post(
            f"http://127.0.0.1:{BACKEND_PORT}/api/chat",
            json={
                "report": report_text,
                "messages": [{"role": "user", "content": question}],
                "research_id": report_id,
            },
            timeout=300,
            trust_env=False,
        )
        try:
            payload = response.json()
        except Exception:
            payload = {"raw_text": response.text[:1000]}
        return {
            "status_code": response.status_code,
            "latency_sec": round(time.time() - started, 2),
            "research_id": report_id,
            "question": question,
            "response": payload,
        }
    except Exception as exc:
        return {
            "status_code": None,
            "latency_sec": round(time.time() - started, 2),
            "research_id": report_id,
            "question": question,
            "error": f"{type(exc).__name__}: {exc}",
        }


def probe_only() -> int:
    try:
        run_ab(["close"], timeout=30)
    except Exception:
        pass
    run_ab(
        ["--init-script", str(INIT_SCRIPT), "open", f"http://127.0.0.1:{FRONTEND_PORT}/"],
        timeout=120,
    )
    wait_until("document.querySelector('textarea[aria-label=\"研究问题\"]') !== null", 120, "home prompt")
    api_url = eval_value("localStorage.getItem('GPTR_API_URL')")
    reset = eval_value("window.__plan96Reset ? window.__plan96Reset() : false")
    eval_value("localStorage.removeItem('researchHistory'); localStorage.removeItem('chatBoxSettings'); true")
    run_ab(["--init-script", str(INIT_SCRIPT), "open", f"http://127.0.0.1:{FRONTEND_PORT}/"], timeout=120)
    wait_until("document.querySelector('textarea[aria-label=\"研究问题\"]') !== null", 120, "home prompt after reload")
    hook_after_reload = eval_value("typeof window.__plan96Dump === 'function'")
    fill = run_ab(["fill", 'textarea[aria-label="研究问题"]', "探针问题"], timeout=60)
    click_result = eval_value("document.querySelector('button.wd-start') !== null")
    # 不提交研究，只确认页面和钩子就绪
    probe = {
        "api_url_in_local_storage": api_url,
        "hook_reset": reset,
        "fill_output": fill,
        "start_button_present": click_result,
        "hook_after_open": hook_after_reload,
    }
    screenshot("00_probe_home.png")
    (HERE / "probe_result.json").write_text(json.dumps(probe, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(probe, ensure_ascii=False, indent=1))
    try:
        run_ab(["close"], timeout=30)
    except Exception:
        pass
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe-only", action="store_true")
    args = parser.parse_args()

    WORK.mkdir(parents=True, exist_ok=True)
    env = load_env()
    ollama_proc = None
    dossier_proc = None
    backend_proc = None
    frontend_proc = None
    started = time.time()
    try:
        base_commit = prepare_clean_backend()
        ollama_proc = ensure_ollama(env)
        dossier_proc = start_dossier(env)
        backend_proc = start_backend(env)
        frontend_proc = start_frontend(env)

        if args.probe_only:
            return probe_only()

        try:
            run_ab(["close"], timeout=30)
        except Exception:
            pass

        run_ab(
            ["--init-script", str(INIT_SCRIPT), "open", f"http://127.0.0.1:{FRONTEND_PORT}/"],
            timeout=120,
        )
        wait_until("document.querySelector('textarea[aria-label=\"研究问题\"]') !== null", 150, "home prompt")
        wait_until("localStorage.getItem('GPTR_API_URL') === 'http://127.0.0.1:8100'", 30, "api url")
        eval_value("localStorage.removeItem('researchHistory'); localStorage.removeItem('chatBoxSettings'); window.__plan96Reset(); true")
        run_ab(["--init-script", str(INIT_SCRIPT), "open", f"http://127.0.0.1:{FRONTEND_PORT}/"], timeout=120)
        wait_until("document.querySelector('textarea[aria-label=\"研究问题\"]') !== null", 150, "home prompt after clean")

        try:
            run_ab(["network", "har", "start"], timeout=60)
        except Exception as exc:
            (HERE / "har_start_error.txt").write_text(str(exc), encoding="utf-8")

        result: dict[str, Any] = {
            "finished_at": "",
            "plan": "96",
            "task": TASK_ID,
            "model": (env.get("OPENCODE_MODEL") or "deepseek-v4.1-flash"),
            "base_url": (env.get("OPENCODE_BASE_URL") or "").rstrip("/"),
            "browser_session": SESSION,
            "backend_runtime": "HEAD archive gpt_researcher/backend + working tree backend/server/app.py",
            "base_commit": base_commit,
            "turns": {},
        }

        # Turn 1: ordinary new research from home
        fill_and_click_start(TASK["turn1_query"])
        wait_report_ready(1, 900, "turn1")
        screenshot("01_home_report_turn1.png")
        events_t1 = dump_events()
        (HERE / "events_after_turn1.json").write_text(
            json.dumps(events_t1, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        history_t1 = history_items()
        item1 = history_t1[0] if history_t1 else {}
        report1_id = str(item1.get("id") or "")
        if not report1_id:
            raise RuntimeError("turn1 report id missing")
        report1 = backend_report(report1_id)
        snapshot1 = save_snapshot(report1_id, 1)
        result["turns"]["turn1"] = {
            "report": compact_item(item1),
            "report_fields": report_fields(report1),
            "snapshot_reuse": snapshot1.get("reuse"),
            "snapshot_session_id": snapshot1.get("session_id"),
            "snapshot_parent_research_id": snapshot1.get("parent_research_id"),
            "history_count": len(history_t1),
        }

        # Ordinary chat regression on turn1 report
        chat_result = ordinary_chat(
            report1_id,
            str(item1.get("answer") or ""),
            TASK["ordinary_chat_question"],
        )
        (HERE / "ordinary_chat.json").write_text(
            json.dumps(chat_result, ensure_ascii=False, indent=1), encoding="utf-8"
        )

        # Turn 2: continue same session from home report area
        continue_from_current_page(
            TASK["turn2_query"],
            "location.pathname === '/'",
            2,
            "turn2",
        )
        screenshot("02_home_report_turn2.png")
        events_t2 = dump_events()
        (HERE / "events_after_turn2.json").write_text(
            json.dumps(events_t2, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        history_t2 = history_items()
        item2 = history_t2[0] if history_t2 else {}
        report2_id = str(item2.get("id") or "")
        if not report2_id or report2_id == report1_id:
            raise RuntimeError(f"turn2 report id invalid: {report2_id}")
        report2 = backend_report(report2_id)
        snapshot2 = save_snapshot(report2_id, 2)
        result["turns"]["turn2"] = {
            "report": compact_item(item2),
            "report_fields": report_fields(report2),
            "snapshot_reuse": snapshot2.get("reuse"),
            "snapshot_session_id": snapshot2.get("session_id"),
            "snapshot_parent_research_id": snapshot2.get("parent_research_id"),
            "history_count": len(history_t2),
        }

        # Turn 3: reopen /research/{report2} (fresh page load from backend), then continue from detail page
        run_ab(
            [
                "--init-script",
                str(INIT_SCRIPT),
                "open",
                f"http://127.0.0.1:{FRONTEND_PORT}/research/{report2_id}",
            ],
            timeout=120,
        )
        wait_until(
            f"location.pathname === '/research/{report2_id}' && "
            "Array.from(document.querySelectorAll('button')).some(b => b.textContent.trim() === '同会话继续研究')",
            120,
            "detail page ready",
        )
        screenshot("03_detail_report_turn2.png")
        detail_before = eval_value(
            "Array.from(document.querySelectorAll('button')).map(b => b.textContent.trim()).filter(Boolean)"
        )
        (HERE / "detail_page_state.json").write_text(
            json.dumps(
                {
                    "path": f"/research/{report2_id}",
                    "buttons": detail_before,
                    "body_excerpt": str(eval_value("document.body.innerText.slice(0, 600)")),
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        continue_from_current_page(
            TASK["turn3_query"],
            "location.pathname === '/'",
            3,
            "turn3",
        )
        screenshot("04_home_report_turn3.png")
        events_final = dump_events()
        (HERE / "network_events.json").write_text(
            json.dumps(events_final, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        payloads = start_payloads(events_final)
        (HERE / "ws_start_payloads.json").write_text(
            json.dumps(payloads, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        history_t3 = history_items()
        item3 = history_t3[0] if history_t3 else {}
        report3_id = str(item3.get("id") or "")
        if not report3_id or report3_id in {report1_id, report2_id}:
            raise RuntimeError(f"turn3 report id invalid: {report3_id}")
        report3 = backend_report(report3_id)
        snapshot3 = save_snapshot(report3_id, 3)
        result["turns"]["turn3"] = {
            "triggered_from": f"/research/{report2_id}",
            "report": compact_item(item3),
            "report_fields": report_fields(report3),
            "snapshot_reuse": snapshot3.get("reuse"),
            "snapshot_session_id": snapshot3.get("session_id"),
            "snapshot_parent_research_id": snapshot3.get("parent_research_id"),
            "history_count": len(history_t3),
        }
        result["ws_start_payloads"] = payloads
        result["ordinary_chat_status"] = chat_result.get("status_code")
        result["wall_sec"] = round(time.time() - started, 1)
        result["finished_at"] = datetime.now().isoformat(timespec="seconds")
        (HERE / "browser_e2e_result.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
        )

        try:
            run_ab(["network", "har", "stop", str(HERE / "browser_network.har")], timeout=60)
        except Exception as exc:
            (HERE / "har_stop_error.txt").write_text(str(exc), encoding="utf-8")
        try:
            run_ab(["close"], timeout=30)
        except Exception:
            pass
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0
    except Exception as exc:
        (HERE / "e2e_error.txt").write_text(
            f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}", encoding="utf-8"
        )
        print(f"ERROR: {type(exc).__name__}: {exc}")
        traceback.print_exc()
        return 1
    finally:
        try:
            run_ab(["close"], timeout=30)
        except Exception:
            pass
        stop_proc(frontend_proc)
        stop_proc(backend_proc)
        stop_proc(dossier_proc)
        stop_proc(ollama_proc)


if __name__ == "__main__":
    raise SystemExit(main())
