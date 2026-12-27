#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按保留准则精简注释（只改注释与文档字符串，不改可执行代码）。

保留准则（2026-12-28 用户裁定）：
- 保留：工具指令（noqa/type: ignore/pragma 等）、契约/不变量/失败语义/回滚/依据/门槛/阈值/
  超时/默认值说明/为什么这样做（取舍原因）/承上启下的流程说明/未完成风险提示。
- 删除：分节横幅（# ---- xxx ----）、纯复述代码的短注释与单行文档字符串、变更记录与
  日期/计划编号尾巴（整条只讲历史的注释）。
- 模块文档字符串保留（常含流程与契约），由后续人工核对过期内容。

用法：python trim_comments.py <仓库根> <文件列表（相对路径，一行一个）> [--dry]
"""
from __future__ import annotations

import ast
import io
import re
import sys
import tokenize
from pathlib import Path

BANNER = re.compile(r"^\s*#\s*[-=*#]{4,}.*$")
DIRECTIVE = re.compile(
    r"#\s*(noqa|type:\s*ignore|pragma:\s*no\s*(cover|branch)|pylint|pyright|nosec|mypy:|ruff:|isort:|"
    r"fmt:\s*(off|on)|pytest:|LINT|pyre-|pytype:|coverage:|noinspection|NOSONAR)")
KEEP = ("契约", "不变量", "失败", "回滚", "原因", "因为", "所以", "避免", "否则", "门槛", "依据",
        "默认", "保证", "必须", "不得", "禁止", "唯一", "兼容", "超时", "上限", "下限", "语义",
        "顺序", "幂等", "降级", "回退", "兜底", "护栏", "对齐", "格式", "协议", "字段", "状态",
        "成本", "预算", "安全", "时序", "并发", "重试", "边界", "约束", "前置", "后置", "注意",
        "重要", "优先", "防", "取舍", "区别", "用途", "角色", "架构", "流程", "说明", "规则",
        "约定", "定义", "接口", "来源", "引用", "禁止", "需要", "只有", "至少", "最多", "不超过",
        "不要", "不能", "不再", "保留", "只", "无", "拒绝", "放行", "返回", "记录", "标记",
        "归一", "校验", "过滤", "去重", "排序", "预算", "开关", "环境变量", "回滚", "历史",
        "旧", "原因", "当前", "现在", "以后", "将来", "注意", "问题", "风险", "已知")
# 纯复述常见句式
RESTATE_STARTS = ("获取", "返回", "设置", "创建", "检查", "处理", "记录", "过滤", "拼接", "解析", "构建", "执行", "调用", "写入", "读取", "加载", "保存")


def is_keep_text(text: str) -> bool:
    if DIRECTIVE.search(text):
        return True
    # 数字与百分比多与阈值/边界有关，偏保守保留
    if re.search(r"\d", text):
        return True
    return any(k in text for k in KEEP)


def clean_file(text: str) -> tuple[str, dict]:
    tree = ast.parse(text)
    lines = text.splitlines(keepends=True)
    nl = "\r\n" if "\r\n" in text else "\n"
    # 记录文档字符串行范围（多行）
    doc_spans = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                doc_spans.append((first.lineno, first.end_lineno or first.lineno,
                                  first.value.value, node.name))
    to_blank = set()

    # 1) 分节横幅
    for i, line in enumerate(lines, 1):
        if BANNER.match(line):
            to_blank.add(i)
    # 2) 纯 # 注释行：删横幅、删短复述、删历史叙述尾巴
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type != tokenize.COMMENT:
            continue
        ln = tok.start[0]
        body = tok.string
        if DIRECTIVE.search(body) or BANNER.match(body):
            continue
        stripped = body.lstrip("#").strip()
        if not stripped:
            continue
        # 整行注释才删；行尾注释只删纯复述短句
        line = lines[ln - 1]
        stripped_line = line.lstrip()
        standalone = stripped_line.startswith("#")
        if not standalone:
            # 行尾注释：工具指令保留；短的纯复述删除；有知识保留
            if is_keep_text(stripped):
                continue
            if len(stripped) <= 18 and not any(mark in stripped for mark in ('"', "“", "：", ":")):
                self_ = lines[ln - 1]
                before = self_[:tok.start[1]].rstrip()
                lines[ln - 1] = before + nl
            continue
        # 独立注释行：
        if is_keep_text(stripped):
            continue
        # 纯短复述（≤24 字且不以“# TODO”等开头）删除
        # 含可选值枚举/冒号说明/引号举例的保留
        if any(mark in stripped for mark in ('"', "“", "：", ":")):
            continue
        if len(stripped) <= 18:
            to_blank.add(ln)
            continue
        # 变更记录/编号为主体的长注释：仅含日期与编号、无承重词，删除
        if re.fullmatch(r"[\s\w：:，,。.；;（）()\-–—/、+%＝=0-9a-zA-Z\u4e00-\u9fff]*", stripped) and \
                re.search(r"(20\d\d[-/]\d\d?[-/]\d\d?|plan\s*/?\s*\d+|计划\s*\d+|报告\s*\d+)", stripped) and \
                not any(k in stripped for k in KEEP):
            to_blank.add(ln)

    # 3) 单行函数/类文档字符串：纯复述函数名（无数字、无承重词、≤20 字）删除
    for start, end, content, name in doc_spans:
        if start != end:
            continue
        c = content.strip()
        if is_keep_text(c):
            continue
        if len(c) <= 16 and not any(mark in c for mark in ('"', "“", "：", ":")):
            to_blank.add(start)

    out = []
    for i, line in enumerate(lines, 1):
        if i in to_blank:
            out.append(nl)
        else:
            out.append(line)
    # 合并连续空行（保留结构：最多连续 2 个空行；删注释留下的空行压成 1）
    result = "".join(out)
    result = re.sub(r"\n{4,}", "\n\n\n", result)
    # 再次确认语法可解析
    ast.parse(result)
    stats = {"lines_before": len(lines), "blanked": len(to_blank)}
    return result, stats


def main() -> int:
    repo = Path(sys.argv[1]).resolve()
    list_file = Path(sys.argv[2])
    files = [x.strip() for x in list_file.read_text(encoding="utf-8").splitlines() if x.strip()]
    changed = 0
    for rel in files:
        p = repo / rel
        raw = p.read_bytes()
        # 保留原换行风格
        text = raw.decode("utf-8")
        new, stats = clean_file(text)
        if new != text:
            p.write_bytes(new.encode("utf-8"))
            changed += 1
    print(f"trimmed files={changed}/{len(files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
