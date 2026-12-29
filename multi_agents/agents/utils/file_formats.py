import aiofiles
import urllib
import uuid
import mistune
import os

async def write_to_file(filename: str, text: str) -> None:
    if not isinstance(text, str):
        text = str(text)

    text_utf8 = text.encode('utf-8', errors='replace').decode('utf-8')

    async with aiofiles.open(filename, "w", encoding='utf-8') as file:
        await file.write(text_utf8)

async def write_text_to_md(text: str, path: str) -> str:
    task = uuid.uuid4().hex
    file_path = f"{path}/{task}.md"
    await write_to_file(file_path, text)
    print(f"报告已写入 {file_path}")
    return file_path


async def write_md_to_pdf(text: str, path: str) -> str:
    task = uuid.uuid4().hex
    file_path = f"{path}/{task}.pdf"

    try:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        css_path = os.path.join(current_dir, "pdf_styles.css")
        
        from md2pdf.core import md2pdf
        md2pdf(file_path,
               md_content=text,
               css_file_path=css_path,
               base_url=None)
        print(f"报告已写入 {file_path}")
    except Exception as e:
        print(f"将 Markdown 转换为 PDF 时出错：{e}")
        return ""

    encoded_file_path = urllib.parse.quote(file_path)
    return encoded_file_path


async def write_md_to_word(text: str, path: str) -> str:
    task = uuid.uuid4().hex
    file_path = f"{path}/{task}.docx"

    try:
        from htmldocx import HtmlToDocx
        from docx import Document
        html = mistune.html(text)
        doc = Document()
        HtmlToDocx().add_html_to_document(html, doc)

        doc.save(file_path)

        print(f"报告已写入 {file_path}")

        encoded_file_path = urllib.parse.quote(file_path)
        return encoded_file_path

    except Exception as e:
        print(f"将 Markdown 转换为 DOCX 时出错：{e}")
        return ""
