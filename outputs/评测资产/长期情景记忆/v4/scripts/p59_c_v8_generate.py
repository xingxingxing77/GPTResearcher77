# -*- coding: utf-8 -*-
"""plan/27 §2.3：v8 隔离出题调用（13 个子批），SSE 流式（沿用 p50_a 传输）。

请求上下文只有：子批提示词 + 全库摘要 memory_bank_for_generator_v8.json +
本批 allowed 清单 + 历史题避开清单。不接触任何评测读数/冻结集内容。
原始响应留档 frozen/work/w8_raw_<batch>.json（含各输入哈希、响应全文、用量）。

用法：python -I p59_c_v8_generate.py <S1|S2|D1..D4|P1..P3|I1..I4>
"""
import hashlib
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"

import httpx

ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
BANK = WORK / "memory_bank_for_generator_v8.json"
ALLOC = Path(os.environ.get("W8_ALLOC_FILE", str(WORK / "v8_memory_allocation.json")))
AVOID = WORK / "v8_avoid_list.json"

BATCH = sys.argv[1] if len(sys.argv) > 1 else ""
alloc = json.loads(ALLOC.read_text(encoding="utf-8"))
if BATCH not in alloc["batches"]:
    raise SystemExit(f"用法: python -I p59_c_v8_generate.py <{'|'.join(alloc['batches'])}>")
spec = alloc["batches"][BATCH]
PROMPT = WORK / f"generation_prompt_v8_{BATCH}.md"
OUT = WORK / f"w8_raw_{BATCH}.json"
ATTEMPT_DEADLINE_S = 2400.0


def load_key():
    if os.environ.get("ARK_API_KEY"):
        return (os.environ["ARK_API_KEY"],
                os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding"),
                os.environ.get("ARK_GATE_MODEL", "glm-5.3-flash"))
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(ARK_API_KEY|ARK_BASE_URL|ARK_GATE_MODEL)=(.*)$", line.strip())
        if m:
            os.environ.setdefault(m.group(1), m.group(2).strip())
    return (os.environ["ARK_API_KEY"],
            os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding"),
            os.environ.get("ARK_GATE_MODEL", "glm-5.3-flash"))


KEY, BASE, MODEL = load_key()
bank_text = BANK.read_text(encoding="utf-8")
avoid = json.loads(AVOID.read_text(encoding="utf-8"))
avoid_lines = "\n".join(f"- {x['id']}: {x['q']}" for x in avoid["queries"])

NQ = int(spec["id_range"][1][1:]) - int(spec["id_range"][0][1:]) + 1
NA = len(spec["allowed"])
LABEL_RULES = {
    "direct_single": (
        "本批次只写单记忆直接查询（label = \"direct_single\"）。\n"
        "- 每条问题必须能被 evidence 中**恰好 1 条**记忆的摘要**完整回答**（所需关键事实全在这条摘要里）。\n"
        f"- evidence 数组里只有 1 个编号；本批 {NQ} 条查询各用一条**不同**的 allowed 记忆（{NQ} 条正好 {NQ} 条不同记忆，不得复用）。"
    ),
    "direct_double": (
        "本批次只写双记忆直接查询（label = \"direct_double\"）。\n"
        "- 每条问题问**两个事实**，分别落在 evidence 的**两条不同**记忆里，缺一不可；一条记忆答不全。\n"
        f"- evidence 数组恰好 2 个编号；本批 {NQ} 条查询用满 allowed 的 {NA} 条记忆（每条在本批恰好出现 1 次；同一池的另一子批再出现 1 次，全卷合计每条恰好 2 次）。\n"
        "- 同一对记忆只能出现一次；若本批次给了已用配对清单，新配对不得与清单重复（顺序无关）。"
    ),
    "partial": (
        "本批次只写部分查询（label = \"partial\"）。\n"
        "- 问题本身合理，但库里只能回答**一部分**：evidence 中 1–2 条记忆能答出核心的一部分，其余关键事实库里没有。\n"
        "- 必须写 `missing` 字段：一句话说明库里缺的是什么（要具体，如“库里没有 2024 年分省数字”）。\n"
        "- evidence 只能从本批 allowed 里选；每条 allowed 记忆在本批最多出现 1 次。"
    ),
    "irrelevant": (
        "本批次只写无关查询（label = \"irrelevant\"）。\n"
        "- 问题必须听起来自然、可查证，但**给定的整个记忆库**里没有任何记忆能提供有用信息。\n"
        "- evidence 必须是空数组 []，并带 `layer` 字段（本批固定为一个分层，见下）。\n"
        "- 分层含义：L1=问其他领域/其他实体的具体数字（库里没有该对象）；L2=把两个库内主题硬组合、库里没有交叉结论；"
        "L3=时间错位（问旧年份或未来年份，库里只有别的年份）；L4=不存在/未发布的产品、不可核实的预测。\n"
        "- 不要问库里已有话题的泛泛问题；要问具体的、能判断“库里确实答不了”的问题。"
    ),
}
layer = spec.get("layer")
layer_rule = f"\n- 本批 `layer` 固定为 {layer}。" if layer else ""

avoid_pair_text = ""
if spec.get("avoid_pair_batches"):
    pairs = []
    for b in spec["avoid_pair_batches"]:
        raw = WORK / f"w8_raw_{b}.json"
        if not raw.exists():
            continue
        try:
            data = json.loads(raw.read_text(encoding="utf-8"))
            text = data.get("response_text", "")
            s, e = text.find("{"), text.rfind("}")
            obj = json.loads(text[s:e + 1])
            for q in obj.get("queries", []):
                ev = q.get("evidence") or []
                if len(ev) == 2:
                    pairs.append(f"- {' + '.join(sorted(ev))}")
        except Exception:
            continue
    if pairs:
        avoid_pair_text = "\n\n本批已用配对清单（新配对不得重复，顺序无关）：\n" + "\n".join(pairs)

prompt_text = f"""# 冻结查询集 v8 生成提示词·子批 {BATCH}（{spec['label']}，{spec['id_range'][0]}–{spec['id_range'][1]}，共 {int(spec['id_range'][1][1:]) - int(spec['id_range'][0][1:]) + 1} 条）

> 使用方式：本文件全文 + `memory_bank_for_generator_v8.json` 全文 + 本批 allowed 清单 + 历史题避开清单，作为一次 API 调用的全部输入。请求上下文没有其他任何信息。

你是记忆检索评测的**冻结查询集生成者**。基于给定的记忆摘要，编写一批全新的测试查询；生成后封存（记录哈希、不再修改），请一次写好、写严谨。

## 你会拿到什么
1. 全库摘要文件 `memory_bank_for_generator_v8.json`：每条有 `memory_id`（8 位）、`own_query`、`summary`。你只能依据摘要内容出题，不要联网，不要猜摘要之外还有没有别的资料。
2. 本批 allowed 清单：本批查询的 evidence **只能**从这些编号里选，且要遵守下面的用量规则。
3. 历史题避开清单：这些是过去用过的查询。新问题不得与其中任何一条语义重复或措辞近似，必须换角度、换事实、换问法。

## 本批任务
{LABEL_RULES[spec['label']]}{layer_rule}

allowed 记忆编号（本批只能使用这些）：
{json.dumps(spec['allowed'], ensure_ascii=False)}

## 质量红线
1. **禁止照抄**：不要把摘要原句直接当问题；用真实用户的口吻重新组织。
2. **evidence 必须诚实**：答案要点必须逐条能在标注的摘要里指出来；不确定能回答就换题或换记忆。
3. **问法要多样**：问数字/年份的、问机制/原因的、问对比/排名的都要有；不要全是“XX 是多少”。
4. **数字/年份要具体**：能问具体年份、数量、比例、时间点的，不要问“进展如何”这种泛问题。
5. **避开历史题**：语义和措辞都要避开；同一事实换一种问法也算重复。

## 历史题避开清单（部分）
{avoid_lines[:60000]}

## 输出格式
只输出一个 JSON 对象（不要 markdown 代码块、不要解释文字）：
{{
  "counts": {{"{spec['label']}": <实际条数>}},
  "queries": [
    {{"id": "{spec['id_range'][0]}", "theme": "Z01", "label": "{spec['label']}", "evidence": ["xxxxxxxx"], "q": "……"{', "missing": "……"' if spec['label'] == 'partial' else ''}{', "layer": "' + str(layer) + '"' if spec['label'] == 'irrelevant' else ''}}}
  ]
}}

- `id`：从 {spec['id_range'][0]} 到 {spec['id_range'][1]} 连续编号，不得跳号。
- `theme`：自己归纳的主题代码（Z01、Z02……同一主题共用一个代码）。
- `evidence` 里的编号只能来自上面的 allowed 清单，拼写完全一致（8 位小写十六进制）。
{avoid_pair_text}
"""

PROMPT.write_text(prompt_text, encoding="utf-8")
user_content = (prompt_text + "\n\n---\n\n以下是 `memory_bank_for_generator_v8.json` 的完整内容：\n\n" + bank_text)

system = ("你是严谨的记忆检索评测出题员。你只依据给定的记忆摘要出题，evidence 标注必须诚实。"
          "最终只输出一个 JSON 对象，不要输出任何解释文字或 markdown 代码块。")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def call_stream(max_tokens: int):
    body = {"model": MODEL, "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": user_content}], "stream": True}
    tb = os.environ.get("W8_THINKING_BUDGET")
    if tb:
        body["thinking"] = {"type": "enabled", "budget_tokens": int(tb)}
    headers = {"x-api-key": KEY, "anthropic-version": "2023-06-01", "accept": "text/event-stream"}
    text_parts, usage, stop_reason = [], {}, None
    t0 = time.time()
    try:
        with httpx.Client(trust_env=False,
                          timeout=httpx.Timeout(60.0, read=300.0, write=60.0, pool=60.0)) as client:
            with client.stream("POST", f"{BASE}/v1/messages", headers=headers, json=body) as resp:
                if resp.status_code != 200:
                    detail = resp.read().decode("utf-8", "replace")[:300]
                    return None, None, None, f"http {resp.status_code}: {detail}"
                for line in resp.iter_lines():
                    if time.time() - t0 > ATTEMPT_DEADLINE_S:
                        return None, None, None, "attempt deadline exceeded"
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        ev = json.loads(payload)
                    except Exception:
                        continue
                    et = ev.get("type")
                    if et == "content_block_delta":
                        d = ev.get("delta") or {}
                        if d.get("type") == "text_delta":
                            text_parts.append(d.get("text", ""))
                    elif et == "message_delta":
                        stop_reason = (ev.get("delta") or {}).get("stop_reason") or stop_reason
                        u = ev.get("usage") or {}
                        if u.get("output_tokens"):
                            usage["output_tokens"] = u["output_tokens"]
                    elif et == "message_start":
                        u = ((ev.get("message") or {}).get("usage") or {})
                        if u.get("input_tokens"):
                            usage["input_tokens"] = u["input_tokens"]
                    elif et == "error":
                        return None, None, None, f"stream error: {str(ev)[:300]}"
    except Exception as e:
        return None, None, None, f"{type(e).__name__}: {str(e)[:200]}"
    return "".join(text_parts), usage, stop_reason, None


record = {
    "batch": BATCH, "label": spec["label"], "id_range": spec["id_range"],
    "prompt_file": PROMPT.name, "prompt_sha256": sha(PROMPT.read_bytes()),
    "bank_file": BANK.name, "bank_sha256": sha(BANK.read_bytes()),
    "alloc_sha256": sha(ALLOC.read_bytes()), "avoid_sha256": sha(AVOID.read_bytes()),
    "allowed_sha256": sha(json.dumps(spec["allowed"]).encode("utf-8")),
    "model": MODEL, "base_url": BASE,
    "transport": "SSE 流式（沿用 plan/26 修订 1）",
    "temperature": "API 默认（未传 temperature）",
    "thinking_budget": os.environ.get("W8_THINKING_BUDGET"),
    "request_user_chars": len(user_content),
    "attempts": [], "generated_at": datetime.now(timezone.utc).isoformat(),
}

final_text, final_usage, final_stop = None, None, None
for attempt in range(1, 3):
    for mt in (65536, 32768, 16384):
        text, usage, stop, err = call_stream(mt)
        att = {"attempt": attempt, "max_tokens": mt}
        if err:
            att["error"] = err
            record["attempts"].append(att)
            if "http 400" in err and ("max_tokens" in err or "token" in err.lower()):
                continue
            break
        att.update({"stop_reason": stop,
                    "usage": {"input_tokens": (usage or {}).get("input_tokens"),
                              "output_tokens": (usage or {}).get("output_tokens")},
                    "text_chars": len(text)})
        record["attempts"].append(att)
        if stop == "max_tokens":
            text = None
        else:
            final_text, final_usage, final_stop = text, usage, stop
        break
    if final_text is not None:
        break
    time.sleep(5)

if final_text is None:
    OUT.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    raise SystemExit(f"[FAIL] 批次 {BATCH} 两次尝试均未得到完整输出，详见 {OUT.name}")

record["response_text"] = final_text
record["stop_reason"] = final_stop
record["usage"] = {"input_tokens": (final_usage or {}).get("input_tokens"),
                   "output_tokens": (final_usage or {}).get("output_tokens")}
record["response_sha256"] = sha(final_text.encode("utf-8"))
OUT.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[OK] {BATCH} 完成：{len(final_text)} 字符，stop={final_stop}，"
      f"用量 输入{record['usage']['input_tokens']}/输出{record['usage']['output_tokens']}，写入 {OUT.name}")
