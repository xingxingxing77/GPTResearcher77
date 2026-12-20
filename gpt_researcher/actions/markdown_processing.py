import logging
import re
import markdown
from typing import List, Dict

logger = logging.getLogger(__name__)

def extract_headers(markdown_text: str) -> List[Dict]:
    """
    从 markdown 文本中提取标题。

    Args:
        markdown_text (str): 待处理的 markdown 文本。

    Returns:
        List[Dict]: 表示标题层级结构的字典列表。
    """
    headers = []
    parsed_md = markdown.markdown(markdown_text)
    lines = parsed_md.split("\n")

    stack = []
    for line in lines:
        if line.startswith("<h") and len(line) > 2 and line[2].isdigit():
            level = int(line[2])
            header_text = line[line.index(">") + 1 : line.rindex("<")]

            while stack and stack[-1]["level"] >= level:
                stack.pop()

            header = {
                "level": level,
                "text": header_text,
            }
            if stack:
                stack[-1].setdefault("children", []).append(header)
            else:
                headers.append(header)

            stack.append(header)

    return headers

def extract_sections(markdown_text: str) -> List[Dict[str, str]]:
    """
    从子主题报告中提取所有已写章节。

    Args:
        markdown_text (str): 子主题报告文本。

    Returns:
        List[Dict[str, str]]: 章节列表，每个章节是包含
        'section_title' 和 'written_content' 的字典。
    """
    sections = []
    parsed_md = markdown.markdown(markdown_text)
    
    pattern = r'<h\d>(.*?)</h\d>(.*?)(?=<h\d>|$)'
    matches = re.findall(pattern, parsed_md, re.DOTALL)
    
    for title, content in matches:
        clean_content = re.sub(r'<.*?>', '', content).strip()
        if clean_content:
            sections.append({
                "section_title": title.strip(),
                "written_content": clean_content
            })
    
    return sections

def table_of_contents(markdown_text: str) -> str:
    """
    为给定 markdown 文本生成目录。

    Args:
        markdown_text (str): 待处理的 markdown 文本。

    Returns:
        str: 生成的目录。
    """
    def generate_table_of_contents(headers, indent_level=0):
        toc = ""
        for header in headers:
            toc += " " * (indent_level * 4) + "- " + header["text"] + "\n"
            if "children" in header:
                toc += generate_table_of_contents(header["children"], indent_level + 1)
        return toc

    try:
        headers = extract_headers(markdown_text)
        toc = "## Table of Contents\n\n" + generate_table_of_contents(headers)
        return toc
    except Exception as e:
        logger.warning("table_of_contents 异常：%s", e)
        return markdown_text

def add_references(report_markdown: str, visited_urls: set) -> str:
    """
    为 markdown 报告添加参考文献。

    Args:
        report_markdown (str): 现有的 markdown 报告。
        visited_urls (set): 研究过程中访问过的 URL 集合。

    Returns:
        str: 添加参考文献后的 markdown 报告。
    """
    try:
        url_markdown = "\n\n\n## References\n\n"
        # 排序以保证参考文献列表顺序确定。``visited_urls`` 是集合，
        # 其迭代顺序在每次运行（以及不同进程）之间都可能不同，
        # 这会导致相同输入生成的报告 References 章节不可复现。
        url_markdown += "".join(f"- [{url}]({url})\n" for url in sorted(visited_urls))
        updated_markdown_report = report_markdown + url_markdown
        return updated_markdown_report
    except Exception as e:
        logger.warning("添加来源 URL 时发生异常：%s", e)
        return report_markdown