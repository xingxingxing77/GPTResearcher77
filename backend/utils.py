import aiofiles
import urllib
import mistune
import os

async def write_to_file(filename: str, text: str) -> None:
    if not isinstance(text, str):
        text = str(text)

    text_utf8 = text.encode('utf-8', errors='replace').decode('utf-8')

    async with aiofiles.open(filename, "w", encoding='utf-8') as file:
        await file.write(text_utf8)

async def write_text_to_md(text: str, filename: str = "") -> str:
    import uuid

    safe_name = (filename or "").strip()[:60] or f"report-{uuid.uuid4().hex[:12]}"
    safe_name = safe_name.replace("/", "-").replace("\\", "-")
    os.makedirs("outputs", exist_ok=True)
    file_path = f"outputs/{safe_name}.md"
    await write_to_file(file_path, text)
    return urllib.parse.quote(file_path)

def _preprocess_images_for_pdf(text: str) -> str:
    import re
    
    base_path = os.path.abspath(".")
    
    def replace_image_url(match):
        alt_text = match.group(1)
        url = match.group(2)
        
        if url.startswith("/outputs/"):
            abs_path = os.path.join(base_path, url.lstrip("/"))
            return f"![{alt_text}]({abs_path})"
        return match.group(0)
    
    pattern = r'!\[([^\]]*)\]\((/outputs/[^)]+)\)'
    return re.sub(pattern, replace_image_url, text)



def _find_cjk_font() -> tuple[str, str] | None:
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
    import uuid

    safe_name = (filename or "").strip()[:60] or f"report-{uuid.uuid4().hex[:12]}"
    safe_name = safe_name.replace("/", "-").replace("\\", "-")
    os.makedirs("outputs", exist_ok=True)
    file_path = f"outputs/{safe_name}.pdf"

    try:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        css_path = os.path.join(current_dir, "styles", "pdf_styles.css")
        
        processed_text = _preprocess_images_for_pdf(text)
        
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
        print(f"主 PDF 渲染器失败：{e}")
        try:
            if _write_pdf_with_pymupdf(text, file_path):
                print(f"已使用 PyMuPDF 兜底写入 PDF：{file_path}")
            else:
                print("PyMuPDF 兜底生成的是空 PDF")
                return ""
        except Exception as fallback_error:
            print(f"PyMuPDF PDF 兜底失败：{fallback_error}")
            return ""

    encoded_file_path = urllib.parse.quote(file_path)
    return encoded_file_path

async def write_md_to_word(text: str, filename: str = "") -> str:
    import uuid

    safe_name = (filename or "").strip()[:60] or f"report-{uuid.uuid4().hex[:12]}"
    safe_name = safe_name.replace("/", "-").replace("\\", "-")
    os.makedirs("outputs", exist_ok=True)
    file_path = f"outputs/{safe_name}.docx"

    try:
        from docx import Document
        from htmldocx import HtmlToDocx
        html = mistune.html(text)
        doc = Document()
        HtmlToDocx().add_html_to_document(html, doc)

        doc.save(file_path)

        print(f"报告已写入 {file_path}")

        encoded_file_path = urllib.parse.quote(file_path)
        return encoded_file_path

    except Exception as e:
        print(f"将 Markdown 转为 DOCX 时出错：{e}")
        return ""
