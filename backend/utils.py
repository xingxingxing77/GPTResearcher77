import aiofiles
import urllib
import mistune
import os

async def write_to_file(filename: str, text: str) -> None:
    """以 UTF-8 编码异步将文本写入文件。

    Args:
        filename (str): 要写入的文件名。
        text (str): 要写入的文本。
    """
    # 确保文本是字符串
    if not isinstance(text, str):
        text = str(text)

    # 将文本转为 UTF-8，替换掉可能引发问题的字符
    text_utf8 = text.encode('utf-8', errors='replace').decode('utf-8')

    async with aiofiles.open(filename, "w", encoding='utf-8') as file:
        await file.write(text_utf8)

async def write_text_to_md(text: str, filename: str = "") -> str:
    """将文本写入 Markdown 文件并返回文件路径。

    Args:
        text (str): 要写入 Markdown 文件的文本。

    Returns:
        str: 生成的 Markdown 文件路径。
    """
    import uuid

    safe_name = (filename or "").strip()[:60] or f"report-{uuid.uuid4().hex[:12]}"
    safe_name = safe_name.replace("/", "-").replace("\\", "-")
    os.makedirs("outputs", exist_ok=True)
    file_path = f"outputs/{safe_name}.md"
    await write_to_file(file_path, text)
    return urllib.parse.quote(file_path)

def _preprocess_images_for_pdf(text: str) -> str:
    """将网络图片 URL 转换为绝对文件路径，以用于 PDF 生成。
    
    将 /outputs/images/... 形式的 URL 转为 weasyprint 能够解析的
    绝对 file:// 路径。
    """
    import re
    
    base_path = os.path.abspath(".")
    
    # 匹配带 /outputs/ URL 的 markdown 图片
    def replace_image_url(match):
        alt_text = match.group(1)
        url = match.group(2)
        
        # 将 /outputs/... 转为绝对路径
        if url.startswith("/outputs/"):
            abs_path = os.path.join(base_path, url.lstrip("/"))
            return f"![{alt_text}]({abs_path})"
        return match.group(0)
    
    # 匹配 ![alt text](/outputs/images/...)
    pattern = r'!\[([^\]]*)\]\((/outputs/[^)]+)\)'
    return re.sub(pattern, replace_image_url, text)



def _find_cjk_font() -> tuple[str, str] | None:
    """为 PyMuPDF 回退渲染寻找可嵌入的中文字体。"""
    names = ["msyh.ttc", "msyh.ttf", "simhei.ttf", "simsun.ttc"]
    roots = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")]
    roots.extend(["/usr/share/fonts", "/usr/local/share/fonts"])
    for root in roots:
        if not os.path.isdir(root):
            continue
        for name in names:
            candidate = os.path.join(root, name)
            if os.path.isfile(candidate):
                return candidate, os.path.dirname(candidate)
        for dirpath, _, files in os.walk(root):
            for filename in files:
                lowered = filename.lower()
                if "notosanscjk" in lowered or "notoserifcjk" in lowered or "wqy-zenhei" in lowered:
                    candidate = os.path.join(dirpath, filename)
                    return candidate, dirpath
    return None


def _markdown_images_to_file_uris(html: str) -> str:
    import re
    from pathlib import Path as _Path

    def replace_src(match):
        prefix, src, suffix = match.group(1), match.group(2), match.group(3)
        if src.startswith("/outputs/"):
            local = os.path.join(os.path.abspath("."), src.lstrip("/"))
            if os.path.isfile(local):
                return f"{prefix}{_Path(local).as_uri()}{suffix}"
        if os.path.isabs(src) and os.path.isfile(src):
            return f"{prefix}{_Path(src).as_uri()}{suffix}"
        return match.group(0)

    return re.sub(r'(<img\b[^>]*\bsrc=")([^"]+)(")', replace_src, html, flags=re.IGNORECASE)


def _write_pdf_with_pymupdf(text: str, file_path: str) -> bool:
    """当 WeasyPrint 不可用时，用已有的 PyMuPDF 生成可读 PDF。

    使用 PyMuPDF Story 做 HTML/CSS 排版，嵌入系统中文字体后做字体子集化，
    避免单个报告 PDF 因整套字体而膨胀。
    """
    import markdown as markdown_lib
    import pymupdf

    processed = _preprocess_images_for_pdf(text)
    html = markdown_lib.markdown(
        processed,
        extensions=["tables", "fenced_code", "sane_lists", "nl2br"],
    )
    html = _markdown_images_to_file_uris(html)

    font = _find_cjk_font()
    font_rule = ""
    archive = None
    if font:
        font_path, font_dir = font
        archive = pymupdf.Archive(font_dir)
        font_name = os.path.basename(font_path)
        font_rule = f"@font-face {{ font-family: ReportCJK; src: url({font_name}); }}"

    css = f"""
    {font_rule}
    body {{ font-family: ReportCJK, sans-serif; font-size: 11pt; line-height: 1.7; color: #333333; }}
    h1 {{ font-size: 20pt; line-height: 1.4; margin: 0 0 14pt; }}
    h2 {{ font-size: 15pt; line-height: 1.5; margin: 18pt 0 8pt; }}
    h3 {{ font-size: 12.5pt; line-height: 1.5; margin: 14pt 0 6pt; }}
    p {{ margin: 0 0 8pt; }}
    ul, ol {{ margin: 0 0 8pt 18pt; padding: 0; }}
    li {{ margin: 0 0 4pt; }}
    table {{ border-collapse: collapse; width: 100%; margin: 8pt 0 12pt; font-size: 9.5pt; }}
    th, td {{ border: 1px solid #cccccc; padding: 5pt 6pt; text-align: left; vertical-align: top; }}
    th {{ background: #f2f2f2; }}
    pre {{ background: #f5f5f5; padding: 8pt; font-size: 9pt; white-space: pre-wrap; }}
    code {{ font-family: monospace; font-size: 9pt; }}
    blockquote {{ border-left: 2pt solid #cccccc; margin: 8pt 0; padding: 2pt 10pt; color: #666666; }}
    img {{ max-width: 100%; }}
    """

    temporary = file_path + ".tmp.pdf"
    writer = None
    try:
        writer = pymupdf.DocumentWriter(temporary)
        story = pymupdf.Story(html=html, user_css=css, archive=archive)
        page_rect = pymupdf.paper_rect("a4")
        content_rect = page_rect + (36, 36, -36, -36)
        more = 1
        pages = 0
        while more and pages < 200:
            device = writer.begin_page(page_rect)
            more, _ = story.place(content_rect)
            story.draw(device)
            writer.end_page()
            pages += 1
        writer.close()
        writer = None

        document = pymupdf.open(temporary)
        try:
            document.subset_fonts()
        except Exception:
            pass
        document.save(file_path, garbage=4, deflate=True)
        document.close()
    finally:
        if writer is not None:
            try:
                writer.close()
            except Exception:
                pass
        if os.path.exists(temporary):
            os.remove(temporary)

    return os.path.isfile(file_path) and os.path.getsize(file_path) > 0


async def write_md_to_pdf(text: str, filename: str = "") -> str:
    """将 Markdown 文本转换为 PDF 文件并返回文件路径。

    Args:
        text (str): 要转换的 Markdown 文本。

    Returns:
        str: 生成的 PDF 文件路径（已编码）。
    """
    import uuid

    # 文件名为空或仅含空白时，之前会写出 "outputs/.pdf"，
    # 导致下载界面异常（#1718）。这里改用稳定且非空的基本文件名。
    safe_name = (filename or "").strip()[:60] or f"report-{uuid.uuid4().hex[:12]}"
    # 替换路径分隔符，确保 PDF 仍位于 outputs/ 下。
    safe_name = safe_name.replace("/", "-").replace("\\", "-")
    os.makedirs("outputs", exist_ok=True)
    file_path = f"outputs/{safe_name}.pdf"

    try:
        # 相对本 backend 模块解析 css 路径，避免依赖
        # 当前工作目录。
        current_dir = os.path.dirname(os.path.abspath(__file__))
        css_path = os.path.join(current_dir, "styles", "pdf_styles.css")
        
        # 预处理图片 URL 以兼容 PDF
        processed_text = _preprocess_images_for_pdf(text)
        
        # 将 base_url 设为当前目录，用于解析剩余的相对路径
        base_url = os.path.abspath(".")
        from md2pdf.core import md2pdf
        md2pdf(
               file_path,
               raw=processed_text,
               css=css_path,
               base_url=base_url,
            )
        print(f"报告已写入 {file_path}")
    except Exception as e:
        print(f"Primary PDF renderer failed: {e}")
        try:
            if _write_pdf_with_pymupdf(text, file_path):
                print(f"PDF written with PyMuPDF fallback: {file_path}")
            else:
                print("PyMuPDF fallback produced an empty PDF")
                return ""
        except Exception as fallback_error:
            print(f"PyMuPDF PDF fallback failed: {fallback_error}")
            return ""

    encoded_file_path = urllib.parse.quote(file_path)
    return encoded_file_path

async def write_md_to_word(text: str, filename: str = "") -> str:
    """将 Markdown 文本转换为 DOCX 文件并返回文件路径。

    Args:
        text (str): 要转换的 Markdown 文本。

    Returns:
        str: 生成的 DOCX 文件路径（已编码）。
    """
    import uuid

    safe_name = (filename or "").strip()[:60] or f"report-{uuid.uuid4().hex[:12]}"
    safe_name = safe_name.replace("/", "-").replace("\\", "-")
    os.makedirs("outputs", exist_ok=True)
    file_path = f"outputs/{safe_name}.docx"

    try:
        from docx import Document
        from htmldocx import HtmlToDocx
        # 将报告 markdown 转为 HTML
        html = mistune.html(text)
        # 创建文档对象
        doc = Document()
        # 将报告生成的 html 转换为文档格式
        HtmlToDocx().add_html_to_document(html, doc)

        # 将 docx 文档保存到 file_path
        doc.save(file_path)

        print(f"报告已写入 {file_path}")

        encoded_file_path = urllib.parse.quote(file_path)
        return encoded_file_path

    except Exception as e:
        print(f"将 Markdown 转为 DOCX 时出错：{e}")
        return ""
