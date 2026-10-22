"""网页抓取的工具函数。

本模块提供从网页中提取内容、图片以及处理 HTML 的辅助函数。
"""

import hashlib
import logging
import re
from urllib.parse import parse_qs, urljoin, urlparse

import bs4
from bs4 import BeautifulSoup


def get_relevant_images(soup: BeautifulSoup, url: str) -> list:
    """从页面中提取相关图片"""
    image_urls = []
    
    try:
        # 查找所有带 src 属性的 img 标签
        all_images = soup.find_all('img', src=True)
        
        for img in all_images:
            img_src = urljoin(url, img['src'])
            if img_src.startswith(('http://', 'https://')):
                score = 0
                # 检查是否含相关 class
                if any(cls in img.get('class', []) for cls in ['header', 'featured', 'hero', 'thumbnail', 'main', 'content']):
                    score = 4  # 较高分数
                # 检查尺寸属性
                elif img.get('width') and img.get('height'):
                    width = parse_dimension(img['width'])
                    height = parse_dimension(img['height'])
                    if width and height:
                        if width >= 2000 and height >= 1000:
                            score = 3  # 中等分数（超大图片）
                        elif width >= 1600 or height >= 800:
                            score = 2  # 较低分数
                        elif width >= 800 or height >= 500:
                            score = 1  # 最低分数
                        elif width >= 500 or height >= 300:
                            score = 0  # 最低分数
                        else:
                            continue  # 跳过小尺寸图片
                
                image_urls.append({'url': img_src, 'score': score})
        
        # 按分数排序（高到低）
        sorted_images = sorted(image_urls, key=lambda x: x['score'], reverse=True)
        
        return sorted_images[:10]  # 确保总共最多返回 10 张图片
    
    except Exception as e:
        logging.error(f"get_relevant_images 出错：{e}")
        return []

def parse_dimension(value: str) -> int:
    """解析尺寸值，兼容 px 单位"""
    if value.lower().endswith('px'):
        value = value[:-2]  # 去掉 'px' 后缀
    try:
        # 先转为 float，以处理 '409.12' 这类小数值
        return int(float(value))
    except (ValueError, TypeError) as e:
        # 非数值尺寸（如 '100%'、'auto'、'50em'）在真实页面中很常见，
        # 属于预期情况；用 debug 级别记录，避免刷屏 stdout。
        logging.debug("无法解析尺寸值 %r：%s", value, e)
        return None

def extract_title(soup: BeautifulSoup) -> str:
    """从 BeautifulSoup 对象中提取标题文本。

    始终返回字符串。空的 ``<title></title>`` 返回 ``""``（而非 ``None``），
    标题内含嵌套标签（如 ``<title><span>x</span></title>``）时返回其文本内容，
    而不是原始内部 HTML。
    """
    title_tag = soup.title
    if not title_tag:
        return ""
    return title_tag.get_text(strip=True)

def get_image_hash(image_url: str) -> str:
    """基于图片文件名和关键查询参数计算一个简易哈希"""
    try:
        parsed_url = urlparse(image_url)
        
        # 提取文件名
        filename = parsed_url.path.split('/')[-1]
        
        # 提取关键查询参数（如 CDN 图片使用的 'url'）
        query_params = parse_qs(parsed_url.query)
        essential_params = query_params.get('url', [])
        
        # 合并文件名与关键参数
        image_identifier = filename + ''.join(essential_params)
        
        # 计算哈希
        return hashlib.md5(image_identifier.encode()).hexdigest()
    except Exception as e:
        logging.error(f"计算图片 {image_url} 的哈希时出错：{e}")
        return None


def clean_soup(soup: BeautifulSoup) -> BeautifulSoup:
    """清理 soup，移除不需要的标签"""
    for tag in soup.find_all(
        [
            "script",
            "style",
            "footer",
            "header",
            "nav",
            "menu",
            "sidebar",
            "svg",
        ]
    ):
        tag.decompose()

    disallowed_class_set = {"nav", "menu", "sidebar", "footer"}

    # 清理带特定 class 的标签
    def does_tag_have_disallowed_class(elem) -> bool:
        if not isinstance(elem, bs4.Tag):
            return False

        return any(
            cls_name in disallowed_class_set for cls_name in elem.get("class", [])
        )

    for tag in soup.find_all(does_tag_have_disallowed_class):
        tag.decompose()

    return soup


def get_text_from_soup(soup: BeautifulSoup) -> str:
    """从 soup 中提取相关文本，并做额外过滤"""
    text = soup.get_text(strip=True, separator="\n")
    # 移除多余空白
    text = re.sub(r"\s{2,}", " ", text)
    return text