"""P9 预备件：用后端真实导出代码在隔离目录生成三个格式的导出文件。

CWD 必须是本脚本所在目录（p9run），文件会落在 p9run/outputs/ 下。
生成的文件供 stub_p9.py 的 /outputs 静态挂载与 NOFILE/happy 场景引用。
"""

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]  # 仓库根
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

os.chdir(Path(__file__).resolve().parent)

from utils import write_md_to_pdf, write_md_to_word, write_text_to_md  # noqa: E402

REPORT_TEXT = """# P9 导出验证

## 一、结论

本报告由协议桩驱动的移动端导出验收使用，正文包含中文与列表，用于核对三种格式的真实字节。

## 二、要点

- DOCX 应为 ZIP 容器，内含 word/document.xml；
- PDF 应为 %PDF 头，中文可提取；
- Markdown 应与正文一致。
"""

FILEBASE = "p9-export"


async def main() -> None:
    results = {
        "md": await write_text_to_md(REPORT_TEXT, FILEBASE),
        "docx": await write_md_to_word(REPORT_TEXT, FILEBASE),
        "pdf": await write_md_to_pdf(REPORT_TEXT, FILEBASE),
    }
    lines = []
    for key, raw in results.items():
        target = Path(raw.strip())
        lines.append(f"{key}={raw} exists={target.exists()} size={target.stat().st_size if target.exists() else 0}")
    out = Path("gen-export-result.txt")
    out.write_text("\n".join(lines), encoding="utf-8")
    print("written to gen-export-result.txt")


if __name__ == "__main__":
    asyncio.run(main())
