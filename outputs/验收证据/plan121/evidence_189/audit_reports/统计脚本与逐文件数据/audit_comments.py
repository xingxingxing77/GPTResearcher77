# -*- coding: utf-8 -*-
"""只读注释盘点脚本：只读取仓库内文件，结果写到仓库外的临时目录。

用法：
  python audit_comments.py <仓库根目录> <输出目录> [main|supplement]
  supplement 模式改扫“任务清单之外但仓库里存在”的目录（evals、deep_agents、tools 等）。
"""
import ast
import io
import json
import os
import re
import sys
import tokenize
from collections import defaultdict

ROOT = sys.argv[1] if len(sys.argv) > 1 else r"E:\GPT Researcher"
OUT_DIR = sys.argv[2] if len(sys.argv) > 2 else r"C:\Users\LUBIYUE\AppData\Local\Temp\comment_audit_a"
MODE = sys.argv[3] if len(sys.argv) > 3 else "main"

EXCL_ANY = {".venv", "node_modules", "outputs", ".worktrees", ".git", "__pycache__",
            ".zcode", ".agent-handoff", "frontend", "docs"}
if MODE == "main":
    SCOPE_TOPS = ["gpt_researcher", "backend", "multi_agents", "tests", "scripts", "reranker"]
else:
    SCOPE_TOPS = ["evals", "deep_agents", "tools", "mcp-server", "skills"]

CJK = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
REF_PATTERNS = {
    "plan/N": re.compile(r"plan/\d+"),
    "计划N": re.compile(r"计划\s?\d+"),
    "报告N": re.compile(r"报告\s?\d+"),
    "evidence_N": re.compile(r"evidence[_ ]?\d+"),
    "pNN_x": re.compile(r"\bp\d{2,3}_\w+"),
    "契约N": re.compile(r"契约\s?[A-Z]?\d+"),
    "Dn冒号": re.compile(r"D\d+[:：]"),
}
FEATS = dict(REF_PATTERNS)
FEATS.update({
    "日期": re.compile(r"20\d\d-\d\d-\d\d"),
    "规则词": re.compile(r"不得|禁止|必须|严禁|不要|⛔|不能"),
    "变更叙述词": re.compile(r"修复|改为|改成|新增|此前|曾经|历史|临时|兼容|旧实现|原实现"),
    "待办": re.compile(r"TODO|FIXME|XXX|HACK"),
    "分节横幅": re.compile(r"^\s*#\s*[-=─═]{6,}"),
})
CODE_KW = re.compile(
    r"(^|\s)(return|import|from|def|class|if|elif|else|for|while|with|try|except|finally|raise|"
    r"print|assert|yield|lambda|pass|break|continue|async|await|not|and|or|del|global|nonlocal)\b")
STRICT_KW = re.compile(
    r"^(@|return\b|import\b|from\b|def\b|class\b|if\b|elif\b|else\b|for\b|while\b|with\b|try\b|except\b|"
    r"finally\b|raise\b|print\b|assert\b|async\b|[)\]}]|\"\"\"|''')")
STRICT_ASSIGN = re.compile(r"^[A-Za-z_][\w\.\[\]'\"']*\s*=[^=]")

TRIVIAL = {tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT, tokenize.INDENT,
           tokenize.DEDENT, tokenize.ENCODING, tokenize.ENDMARKER}

KEYS = ["files", "total_lines", "blank", "code", "pure", "trail", "doc", "funcs", "funcs_doc",
        "classes", "classes_doc", "has_mod_doc", "funcs_prev_comment", "comment_units",
        "doc_units", "cjk_comment_units", "cjk_doc_units", "comment_code_like",
        "comment_code_like_strict", "chars_total", "chars_comment", "chars_code", "chars_doc",
        "other", "ref_comment", "ref_doc", "mod_doc_dates", "mod_doc_refs",
        "files_any_comment", "files_no_pure_no_doc", "files_no_func_doc_at_all",
        "funcs_doc_or_prev", "files_trailing_only", "pure_module", "pure_class", "pure_func"]


def iter_py(base):
    for dp, dn, fn in os.walk(base):
        dn[:] = sorted(d for d in dn if d not in EXCL_ANY and d != "legacy")
        for f in sorted(fn):
            if f.endswith(".py"):
                yield os.path.join(dp, f)


def load_source(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    enc_flag = False
    try:
        enc = tokenize.detect_encoding(io.BytesIO(raw).readline)[0]
    except Exception:
        enc, enc_flag = "utf-8", True
    try:
        src = raw.decode(enc)
    except Exception:
        src, enc_flag = raw.decode("utf-8", errors="replace"), True
    return src.replace("\r\n", "\n").replace("\r", "\n"), enc_flag


def split_lines(src):
    parts = src.split("\n")
    if parts and parts[-1] == "":
        parts.pop()
    return parts


BANNER_ONLY = re.compile(r"^[-=─═_*#~·•\s]+$")


def looks_like_code(txt):
    t = txt.strip()
    if not t or CJK.search(t):
        return False
    if t.startswith("#!") or t.startswith("# -*-"):
        return False
    body = t.lstrip("#").strip()
    if BANNER_ONLY.match(body):  # 分节横幅不算被注释掉的代码
        return False
    return ("=" in t) or ("(" in t) or bool(CODE_KW.search(t))


def looks_like_code_strict(txt):
    t = txt.strip()
    if not t or CJK.search(t):
        return False
    if t.startswith("#!") or t.startswith("# -*-"):
        return False
    body = t.lstrip("#").strip()
    return bool(STRICT_KW.search(body) or STRICT_ASSIGN.match(body))


def blank_rec(path, **kw):
    r = {"path": path, "files": 1, "feats_comment": {}, "feats_doc": {}, "docstrings": [],
         "ratio": 0.0, "fatal": None, "tok_err": None, "syn_err": None, "enc_flag": False}
    for k in KEYS:
        r.setdefault(k, 0)
    r.update(kw)
    return r


def analyse_file(path):
    rel = os.path.relpath(path, ROOT).replace("\\", "/")
    rec = blank_rec(rel, top=rel.split("/")[0] if "/" in rel else "根目录",
                    sub="", feats_comment=defaultdict(int), feats_doc=defaultdict(int))
    src, enc_flag = load_source(path)
    rec["enc_flag"] = enc_flag
    lines = split_lines(src)
    n = len(lines)
    rec["total_lines"] = n
    rec["chars_total"] = sum(len(x.strip()) for x in lines)

    # ---- tokenize ----
    toks = []
    try:
        for t in tokenize.generate_tokens(io.StringIO(src).readline):
            toks.append(t)
    except (tokenize.TokenError, IndentationError, SyntaxError) as e:
        rec["tok_err"] = str(e)[:80]
    comment_rows = {}
    for t in toks:
        if t.type == tokenize.COMMENT:
            comment_rows.setdefault(t.start[0], t.string)
    rec["chars_comment"] = sum(len(s.strip()) for s in comment_rows.values())

    # ---- ast：docstring 与定义 ----
    doc_rows = set()
    func_info = []  # [定义起始行(含装饰器), 是否有 docstring]
    spans = []  # (起始行, 结束行, 函数/类) 用于判断 # 注释所在位置
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        tree = None
        rec["syn_err"] = str(e)[:80]
    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = ("module" if isinstance(node, ast.Module)
                        else "class" if isinstance(node, ast.ClassDef) else "function")
                if kind == "function":
                    rec["funcs"] += 1
                    start = node.decorator_list[0].lineno if node.decorator_list else node.lineno
                    func_info.append([start, False])
                elif kind == "class":
                    rec["classes"] += 1
                if kind != "module":
                    spans.append((node.lineno, node.end_lineno, kind))
                body = node.body
                ds = None
                if (body and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)):
                    ds = body[0]
                if ds is None:
                    continue
                for ln in range(ds.lineno, ds.end_lineno + 1):
                    doc_rows.add(ln)
                text = ds.value.value
                rec["docstrings"].append({"path": rel, "line": ds.lineno,
                                          "nlines": ds.end_lineno - ds.lineno + 1,
                                          "kind": kind, "chars": len(text)})
                if kind == "function":
                    rec["funcs_doc"] += 1
                    func_info[-1][1] = True
                elif kind == "class":
                    rec["classes_doc"] += 1
                else:
                    rec["has_mod_doc"] = 1
                    rec["mod_doc_dates"] = len(FEATS["日期"].findall(text))
                    rec["mod_doc_refs"] = (len(REF_PATTERNS["plan/N"].findall(text))
                                           + len(REF_PATTERNS["计划N"].findall(text)))
                for u in text.split("\n"):
                    u = u.strip()
                    if not u:
                        continue
                    rec["doc_units"] += 1
                    if CJK.search(u):
                        rec["cjk_doc_units"] += 1
                    hit_ref = False
                    for name, rx in FEATS.items():
                        if name == "分节横幅":
                            continue  # 只对 # 注释有意义
                        if rx.search(u):
                            rec["feats_doc"][name] += 1
                            if name in REF_PATTERNS:
                                hit_ref = True
                    if hit_ref:
                        rec["ref_doc"] += 1

    # ---- 代码行（docstring 的字符串词牌不算代码）----
    code_rows = set()
    for t in toks:
        if t.type == tokenize.COMMENT:
            continue
        if t.type == tokenize.STRING and t.start[0] in doc_rows:
            continue
        if t.type in TRIVIAL:
            continue
        for ln in range(t.start[0], t.end[0] + 1):
            code_rows.add(ln)

    cat = {}
    for i in range(1, n + 1):
        # docstring 内部的空行也算 docstring 行（属于注释文本），不算空白行
        if i in doc_rows and i not in code_rows:
            cat[i] = "doc+trail" if i in comment_rows else "doc"
            continue
        if lines[i - 1].strip() == "":
            cat[i] = "blank"
            continue
        is_comment = i in comment_rows
        is_code = i in code_rows
        if is_comment:
            cat[i] = "trail" if is_code else "pure"
        elif is_code:
            cat[i] = "code"
        else:
            cat[i] = "other"
    rec["blank"] = sum(1 for v in cat.values() if v == "blank")
    rec["pure"] = sum(1 for v in cat.values() if v == "pure")
    rec["trail"] = sum(1 for v in cat.values() if v in ("trail", "doc+trail"))
    rec["code"] = sum(1 for v in cat.values() if v in ("code", "trail"))
    rec["doc"] = sum(1 for v in cat.values() if v in ("doc", "doc+trail"))
    rec["other"] = sum(1 for v in cat.values() if v == "other")
    rec["chars_doc"] = sum(len(lines[i - 1].strip()) for i in cat if cat[i] in ("doc", "doc+trail"))
    rec["chars_code"] = sum(len(lines[i - 1].strip()) for i in cat
                            if cat[i] == "code") + sum(
        len(lines[i - 1].strip()) - len(comment_rows[i].strip()) for i in cat if cat[i] == "trail")
    rec["funcs_prev_comment"] = sum(1 for s, _ in func_info if s - 1 >= 1 and cat.get(s - 1) == "pure")
    for i, v in cat.items():
        if v != "pure":
            continue
        inner = None
        for s, e, k in spans:
            if s <= i <= e and (inner is None or s > inner[0]):
                inner = (s, e, k)
        if inner is None:
            rec["pure_module"] += 1
        elif inner[2] == "class":
            rec["pure_class"] += 1
        else:
            rec["pure_func"] += 1
    rec["funcs_doc_or_prev"] = sum(1 for s, d in func_info if d or (s - 1 >= 1 and cat.get(s - 1) == "pure"))
    rec["files_any_comment"] = 1 if (rec["pure"] or rec["trail"] or rec["doc"]) else 0
    rec["files_no_pure_no_doc"] = 0 if (rec["pure"] or rec["doc"]) else 1
    rec["files_no_func_doc_at_all"] = 1 if (rec["funcs"] and not rec["funcs_doc"]) else 0
    rec["files_trailing_only"] = 1 if ((rec["pure"] + rec["trail"] + rec["doc"]) and not (rec["pure"] or rec["doc"])) else 0

    # ---- # 注释文本特征 ----
    for ln, txt in comment_rows.items():
        rec["comment_units"] += 1
        if CJK.search(txt):
            rec["cjk_comment_units"] += 1
        hit_ref = False
        for name, rx in FEATS.items():
            if name == "分节横幅":
                if rx.search(lines[ln - 1]):
                    rec["feats_comment"][name] += 1
                continue
            if rx.search(txt):
                rec["feats_comment"][name] += 1
                if name in REF_PATTERNS:
                    hit_ref = True
        if hit_ref:
            rec["ref_comment"] += 1
        if cat.get(ln) == "pure" and looks_like_code(txt):
            rec["comment_code_like"] += 1
            if looks_like_code_strict(txt):
                rec["comment_code_like_strict"] += 1
    rec["feats_comment"] = dict(rec["feats_comment"])
    rec["feats_doc"] = dict(rec["feats_doc"])
    denom = rec["code"] + rec["pure"] + rec["trail"] + rec["doc"]
    rec["ratio"] = (rec["pure"] + rec["trail"] + rec["doc"]) / denom if denom else 0.0
    parts = rel.split("/")
    if parts[0] in ("gpt_researcher", "tests", "backend", "multi_agents", "scripts"):
        rec["sub"] = parts[1] if len(parts) > 2 else "(包根文件)"
    return rec


def collect(tops, include_root_py):
    files = []
    if include_root_py:
        for f in sorted(os.listdir(ROOT)):
            if f.endswith(".py") and os.path.isfile(os.path.join(ROOT, f)):
                files.append(os.path.join(ROOT, f))
    for top in tops:
        base = os.path.join(ROOT, top)
        if os.path.isdir(base):
            files.extend(iter_py(base))
    return files


def pct(a, b):
    return f"{(100.0 * a / b):.1f}%" if b else "-"


def agg(rs):
    out = defaultdict(float)
    for r in rs:
        for k in KEYS:
            out[k] += r.get(k, 0) or 0
        for k in ("feats_comment", "feats_doc"):
            for name, v in r.get(k, {}).items():
                out[k + "|" + name] += v
    denom = out["code"] + out["pure"] + out["trail"] + out["doc"]
    out["ratio"] = (out["pure"] + out["trail"] + out["doc"]) / denom if denom else 0.0
    return out


HDR = ("| 包 | 文件 | 总行 | 空行 | 代码行 | 纯注释行 | 行尾注释行 | docstring行 | 注释占比 | 函数/有doc | "
       "函数doc覆盖 | 类/有doc | 模块doc文件 | 函数上方#注释 | doc或上方#注释 |")


def row(name, rs):
    a = agg(rs)
    print(f"| {name} | {int(a['files'])} | {int(a['total_lines'])} | {int(a['blank'])} | {int(a['code'])} | "
          f"{int(a['pure'])} | {int(a['trail'])} | {int(a['doc'])} | {a['ratio']*100:.1f}% | "
          f"{int(a['funcs'])}/{int(a['funcs_doc'])} | {pct(a['funcs_doc'], a['funcs'])} | "
          f"{int(a['classes'])}/{int(a['classes_doc'])} | "
          f"{int(a['has_mod_doc'])} | {int(a['funcs_prev_comment'])} | "
          f"{int(a['funcs_doc_or_prev'])}（{pct(a['funcs_doc_or_prev'], a['funcs'])}） |")


def main():
    files = collect(SCOPE_TOPS, include_root_py=(MODE == "main"))
    recs = []
    for p in files:
        try:
            recs.append(analyse_file(p))
        except Exception as e:
            rel = os.path.relpath(p, ROOT).replace("\\", "/")
            recs.append(blank_rec(rel, top=rel.split("/")[0], fatal=repr(e)[:160]))
    os.makedirs(OUT_DIR, exist_ok=True)
    suffix = "" if MODE == "main" else "_supplement"
    with open(os.path.join(OUT_DIR, f"per_file{suffix}.json"), "w", encoding="utf-8") as fh:
        json.dump(recs, fh, ensure_ascii=False, indent=1)

    order = ["根目录"] + SCOPE_TOPS if MODE == "main" else SCOPE_TOPS
    print("\n## 表A 按顶层包统计")
    print(HDR)
    for top in order:
        rs = [r for r in recs if r.get("top") == top]
        if rs:
            row(top, rs)
    if MODE == "main":
        row("产品代码合计(不含tests)", [r for r in recs if r.get("top") != "tests"])
    row("合计", recs)

    print("\n## 表B 各包直接子目录")
    print(HDR)
    for top in order:
        subs = defaultdict(list)
        for r in recs:
            if r.get("top") == top and r.get("sub"):
                subs[r["sub"]].append(r)
        for k in sorted(subs):
            row(top + "/" + k, subs[k])

    docs = [d for r in recs for d in r.get("docstrings", [])]
    total_docs = len(docs)
    single = sum(1 for d in docs if d["nlines"] == 1)
    long5 = sum(1 for d in docs if d["nlines"] >= 5)
    long10 = sum(1 for d in docs if d["nlines"] >= 10)
    print(f"\n## 表C docstring 形态：总数 {total_docs}，单行 {single}（{pct(single, total_docs)}），"
          f"≥5行 {long5}（{pct(long5, total_docs)}），≥10行 {long10}（{pct(long10, total_docs)}）；"
          f"docstring 总行数 {sum(d['nlines'] for d in docs)}")
    for kind in ("module", "class", "function"):
        ks = [d for d in docs if d["kind"] == kind]
        s = sum(1 for d in ks if d["nlines"] == 1)
        l5 = sum(1 for d in ks if d["nlines"] >= 5)
        print(f"- {kind}: 数量 {len(ks)}，单行 {s}（{pct(s, len(ks))}），≥5行 {l5}（{pct(l5, len(ks))}），"
              f"总行数 {sum(d['nlines'] for d in ks)}")
    print("行数分布：" + "；".join(
        f"{lo}-{hi if hi < 10**9 else '∞'}行: {sum(1 for d in docs if lo <= d['nlines'] <= hi)}"
        for lo, hi in [(1, 1), (2, 4), (5, 9), (10, 19), (20, 49), (50, 10**9)]))
    print("最长 docstring 前 10：")
    for d in sorted(docs, key=lambda d: -d["nlines"])[:10]:
        print(f"- {d['path']}:{d['line']} 行数 {d['nlines']} ({d['kind']})")

    print("\n## 表D 注释内容特征（命中行数：#注释 / docstring / 合计；涉及文件数）")
    for name in list(FEATS.keys()) + ["编号引用合计"]:
        c_lines = d_lines = any_files = 0
        for r in recs:
            if name == "编号引用合计":
                c, d = r.get("ref_comment", 0), r.get("ref_doc", 0)
            else:
                c, d = r.get("feats_comment", {}).get(name, 0), r.get("feats_doc", {}).get(name, 0)
            c_lines += c
            d_lines += d
            any_files += 1 if (c or d) else 0
        print(f"| {name} | {c_lines} | {d_lines} | {c_lines + d_lines} | {any_files} |")
    a = agg(recs)
    print(f"中文占比：含 CJK 的注释行 {int(a['cjk_comment_units'] + a['cjk_doc_units'])} / 全部注释行 "
          f"{int(a['comment_units'] + a['doc_units'])} = "
          f"{pct(a['cjk_comment_units'] + a['cjk_doc_units'], a['comment_units'] + a['doc_units'])}"
          f"（#注释 {int(a['cjk_comment_units'])}/{int(a['comment_units'])}，"
          f"docstring {int(a['cjk_doc_units'])}/{int(a['doc_units'])}）")
    print(f"疑似被注释掉的代码（整行#，宽口径）：{int(a['comment_code_like'])} 行；"
          f"严格口径（以关键字/赋值开头）：{int(a['comment_code_like_strict'])} 行")
    print(f"按字符计（去首尾空白）：非空行总字符 {int(a['chars_total'])}，#注释 {int(a['chars_comment'])}，"
          f"docstring {int(a['chars_doc'])}，注释字符占比 {pct(a['chars_comment'] + a['chars_doc'], a['chars_total'])}")

    print("\n## 表D2 内容特征按顶层包（#注释+docstring 命中行数：编号引用/日期/规则词/变更叙述词）与 # 注释位置（模块级/类体内/函数体内）")
    for top in order:
        rs = [r for r in recs if r.get("top") == top]
        if not rs:
            continue
        b = agg(rs)
        print(f"| {top} | {int(b['ref_comment'] + b['ref_doc'])} | "
              f"{int(b['feats_comment|日期'] + b['feats_doc|日期'])} | "
              f"{int(b['feats_comment|规则词'] + b['feats_doc|规则词'])} | "
              f"{int(b['feats_comment|变更叙述词'] + b['feats_doc|变更叙述词'])} | "
              f"{int(b['pure_module'])}/{int(b['pure_class'])}/{int(b['pure_func'])} |")

    print("\n## 表E 注释最重的 15 个文件（按 docstring行+纯注释行+行尾注释行）")
    for r in sorted(recs, key=lambda r: -(r["doc"] + r["pure"] + r["trail"]))[:15]:
        print(f"| {r['path']} | {r['doc']} | {r['pure']} | {r['trail']} | {r['doc'] + r['pure'] + r['trail']} | "
              f"{r['code']} | {r['ratio']*100:.1f}% |")
    print("\n## 表F 注释占比最高的 15 个文件（代码行≥100）")
    big = [r for r in recs if r["code"] >= 100]
    for r in sorted(big, key=lambda r: -r["ratio"])[:15]:
        print(f"| {r['path']} | {r['doc']} | {r['pure']} | {r['trail']} | {r['code']} | {r['ratio']*100:.1f}% |")
    print(f"（代码行≥100 的文件共 {len(big)} 个；占比中位数 "
          f"{sorted(r['ratio'] for r in big)[len(big)//2]*100:.1f}%）")

    print("\n## 表G 变更日志式文件头（模块 docstring 含≥3个日期或≥3个 plan/计划编号）")
    cl = [r for r in recs if r["mod_doc_dates"] >= 3 or r["mod_doc_refs"] >= 3]
    print(f"共 {len(cl)} 个文件（含≥3日期 {sum(1 for r in recs if r['mod_doc_dates'] >= 3)}，"
          f"含≥3编号 {sum(1 for r in recs if r['mod_doc_refs'] >= 3)}）；模块docstring含≥1日期 "
          f"{sum(1 for r in recs if r['mod_doc_dates'] >= 1)}，含≥1编号 "
          f"{sum(1 for r in recs if r['mod_doc_refs'] >= 1)}")
    for r in sorted(cl, key=lambda r: -(r["mod_doc_dates"] + r["mod_doc_refs"]))[:15]:
        print(f"| {r['path']} | 日期 {r['mod_doc_dates']} | 编号 {r['mod_doc_refs']} | "
              f"合计 {r['mod_doc_dates'] + r['mod_doc_refs']} |")

    print("\n## 表H “几乎每个文件、每个方法都有注释”前提检验")
    print(f"有任一注释/docstring 的文件：{int(a['files_any_comment'])}/{len(recs)}"
          f"（{pct(a['files_any_comment'], len(recs))}）；既无纯#注释也无docstring的文件："
          f"{int(a['files_no_pure_no_doc'])}；有函数但无任何函数docstring的文件：{int(a['files_no_func_doc_at_all'])}；"
          f"只有行尾注释的文件：{int(a['files_trailing_only'])}")
    prod = [r for r in recs if r.get("top") != "tests"]
    ap = agg(prod)
    print(f"产品代码（不含tests）：函数 {int(ap['funcs'])}，有docstring {int(ap['funcs_doc'])}"
          f"（{pct(ap['funcs_doc'], ap['funcs'])}），上方紧邻#注释 {int(ap['funcs_prev_comment'])}"
          f"（{pct(ap['funcs_prev_comment'], ap['funcs'])}），二者任一 {int(ap['funcs_doc_or_prev'])}"
          f"（{pct(ap['funcs_doc_or_prev'], ap['funcs'])}）；文件有模块docstring "
          f"{int(ap['has_mod_doc'])}/{len(prod)}（{pct(ap['has_mod_doc'], len(prod))}）；"
          f"类 {int(ap['classes'])} 有doc {int(ap['classes_doc'])}（{pct(ap['classes_doc'], ap['classes'])}）")
    # 文件级分布：函数 docstring 覆盖率
    withf = [r for r in recs if r["funcs"] >= 5]
    full = sum(1 for r in withf if r["funcs"] == r["funcs_doc"])
    half = sum(1 for r in withf if r["funcs_doc"] / r["funcs"] >= 0.5)
    none = sum(1 for r in withf if r["funcs_doc"] == 0)
    print(f"函数≥5个的文件 {len(withf)} 个：函数 docstring 全覆盖 {full}，覆盖≥50% {half}，一个都没有 {none}")
    pw = [r for r in withf if r.get("top") != "tests"]
    print(f"其中产品代码文件 {len(pw)} 个：全覆盖 {sum(1 for r in pw if r['funcs'] == r['funcs_doc'])}，"
          f"覆盖≥50% {sum(1 for r in pw if r['funcs_doc'] / r['funcs'] >= 0.5)}，"
          f"一个都没有 {sum(1 for r in pw if r['funcs_doc'] == 0)}")
    errs = [r for r in recs if r.get("tok_err") or r.get("syn_err") or r.get("enc_flag") or r.get("fatal")]
    print(f"解析异常/编码回退文件数：{len(errs)}")
    for r in errs[:20]:
        print(f"- {r['path']}: tok_err={r.get('tok_err')} syn_err={r.get('syn_err')} enc={r.get('enc_flag')} fatal={r.get('fatal')}")
    print(f"未归类行数：{int(a['other'])}")


if __name__ == "__main__":
    main()
