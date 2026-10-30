import asyncio
import logging
import os
from typing import List, Union
from langchain_community.document_loaders import (
    PyMuPDFLoader,
    TextLoader,
    UnstructuredCSVLoader,
    UnstructuredExcelLoader,
    UnstructuredMarkdownLoader,
    UnstructuredPowerPointLoader,
    UnstructuredWordDocumentLoader
)
from langchain_community.document_loaders import BSHTMLLoader

logger = logging.getLogger(__name__)


class DocumentLoader:

    def __init__(self, path: Union[str, List[str]]):
        self.path = path

    """
    本地文档入口：接受单个目录路径，或文件路径列表；目录会递归遍历，
    逐个文件按扩展名选 loader，最终返回 [{"raw_content", "url"}] 列表。
    url 字段只放文件 basename（不是完整路径），后续引用与来源展示依赖这一点。
    一个可解析文件都没有时直接抛 ValueError，而不是返回空列表。
    调用方是 Local / Hybrid / Azure 三种 report_source 的研究流程。
    """
    async def load(self) -> list:
        tasks = []
        if isinstance(self.path, list):
            for file_path in self.path:
                if os.path.isfile(file_path):  # 确保是有效文件
                    filename = os.path.basename(file_path)
                    file_name, file_extension_with_dot = os.path.splitext(filename)
                    file_extension = file_extension_with_dot.strip(".").lower()
                    tasks.append(self._load_document(file_path, file_extension))
                    
        elif isinstance(self.path, (str, bytes, os.PathLike)):
            for root, dirs, files in os.walk(self.path):
                for file in files:
                    file_path = os.path.join(root, file)
                    file_name, file_extension_with_dot = os.path.splitext(file)
                    file_extension = file_extension_with_dot.strip(".").lower()
                    tasks.append(self._load_document(file_path, file_extension))
                    
        else:
            raise ValueError("path 类型无效。应为 str、bytes、os.PathLike 或其列表。")

        # for root, dirs, files in os.walk(self.path):
        #     for file in files:
        #         file_path = os.path.join(root, file)
        #         file_name, file_extension_with_dot = os.path.splitext(file_path)
        #         file_extension = file_extension_with_dot.strip(".")
        #         tasks.append(self._load_document(file_path, file_extension))

        docs = []
        for pages in await asyncio.gather(*tasks):
            for page in pages:
                if page.page_content:
                    docs.append({
                        "raw_content": page.page_content,
                        "url": os.path.basename(page.metadata['source'])
                    })
                    
        if not docs:
            raise ValueError("🤷 未能加载任何文档！")

        return docs

    async def load_file(self, file_path: str) -> list:
        file_name, file_extension_with_dot = os.path.splitext(os.path.basename(file_path))
        return await self._load_document(file_path, file_extension_with_dot.strip(".").lower())

    async def _load_document(self, file_path: str, file_extension: str) -> list:
        ret_data = []
        try:
            loader_dict = {
                "pdf": PyMuPDFLoader(file_path),
                "txt": TextLoader(file_path, encoding="utf-8"),
                "doc": UnstructuredWordDocumentLoader(file_path),
                "docx": UnstructuredWordDocumentLoader(file_path),
                "pptx": UnstructuredPowerPointLoader(file_path),
                "csv": UnstructuredCSVLoader(file_path, mode="elements"),
                "xls": UnstructuredExcelLoader(file_path, mode="elements"),
                "xlsx": UnstructuredExcelLoader(file_path, mode="elements"),
                "md": UnstructuredMarkdownLoader(file_path),
                "html": BSHTMLLoader(file_path),
                "htm": BSHTMLLoader(file_path)
            }

            loader = loader_dict.get(file_extension, None)
            if loader:
                try:
                    ret_data = loader.load()
                except Exception as e:
                    if file_extension == "txt":
                        try:
                            ret_data = TextLoader(file_path, encoding="gbk").load()
                        except Exception as fallback_error:
                            logger.warning("加载文本文档失败：%s (%s)", file_path, fallback_error)
                    else:
                        logger.warning("加载文档失败：%s (%s)", file_path, e)

        except Exception as e:
            logger.warning("加载文档失败：%s (%s)", file_path, e)

        return ret_data
