
import hashlib
import logging
import re
from urllib.parse import parse_qs, urljoin, urlparse

import bs4
from bs4 import BeautifulSoup


def get_relevant_images(soup: BeautifulSoup, url: str) -> list:
    image_urls = []
    
    try:
        all_images = soup.find_all('img', src=True)
        
        for img in all_images:
            img_src = urljoin(url, img['src'])
            if img_src.startswith(('http://', 'https://')):
                score = 0
                if any(cls in img.get('class', []) for cls in ['header', 'featured', 'hero', 'thumbnail', 'main', 'content']):
                    score = 4
                elif img.get('width') and img.get('height'):
                    width = parse_dimension(img['width'])
                    height = parse_dimension(img['height'])
                    if width and height:
                        if width >= 2000 and height >= 1000:
                            score = 3
                        elif width >= 1600 or height >= 800:
                            score = 2
                        elif width >= 800 or height >= 500:
                            score = 1
                        elif width >= 500 or height >= 300:
                            score = 0
                        else:
                            continue
                
                image_urls.append({'url': img_src, 'score': score})
        
        sorted_images = sorted(image_urls, key=lambda x: x['score'], reverse=True)
        
        return sorted_images[:10]
    
    except Exception as e:
        logging.error(f"get_relevant_images 出错：{e}")
        return []

def parse_dimension(value: str) -> int:
    if value.lower().endswith('px'):
        value = value[:-2]
    try:
        return int(float(value))
    except (ValueError, TypeError) as e:
        logging.debug("无法解析尺寸值 %r：%s", value, e)
        return None

def extract_title(soup: BeautifulSoup) -> str:
    title_tag = soup.title
    if not title_tag:
        return ""
    return title_tag.get_text(strip=True)

def get_image_hash(image_url: str) -> str:
    try:
        parsed_url = urlparse(image_url)
        
        filename = parsed_url.path.split('/')[-1]
        
        query_params = parse_qs(parsed_url.query)
        essential_params = query_params.get('url', [])
        
        image_identifier = filename + ''.join(essential_params)
        
        return hashlib.md5(image_identifier.encode()).hexdigest()
    except Exception as e:
        logging.error(f"计算图片 {image_url} 的哈希时出错：{e}")
        return None


def clean_soup(soup: BeautifulSoup) -> BeautifulSoup:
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
    text = soup.get_text(strip=True, separator="\n")
    text = re.sub(r"\s{2,}", " ", text)
    return text