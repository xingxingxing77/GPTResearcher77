"""GPT Researcher 的 ModelsLab 图片生成提供商。

本模块通过 ModelsLab 的 API 提供图片生成能力，支持
Flux、SDXL、Stable Diffusion 以及 5 万多个社区模型。

API 文档：https://docs.modelslab.com
"""

import asyncio
import hashlib
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

TEXT2IMG_URL = "https://modelslab.com/api/v6/images/text2img"
FETCH_BASE_URL = "https://modelslab.com/api/v6/images/fetch"
MAX_POLL_ATTEMPTS = 12
POLL_INTERVAL_SECONDS = 5


class ModelsLabImageGeneratorProvider:
    """使用 ModelsLab API 生成图片的提供商。

    支持 Flux、SDXL、Stable Diffusion 以及数千个社区模型。
    认证方式为在请求体中携带 API key（而非 Bearer token）。

    Attributes:
        model_id: 要使用的 ModelsLab 模型（默认 "flux"）。
        api_key: 来自 modelslab.com/account/api-key 的 ModelsLab API key。
        output_dir: 保存生成图片的目录。
    """

    DEFAULT_MODEL = "flux"

    def __init__(
        self,
        model_id: Optional[str] = None,
        api_key: Optional[str] = None,
        output_dir: str = "outputs",
    ):
        self.model_id = model_id or self.DEFAULT_MODEL
        self.api_key = api_key or os.getenv("MODELSLAB_API_KEY")
        self.output_dir = Path(output_dir)

        if not self.api_key:
            logger.warning(
                "未找到 ModelsLab API key。请设置 MODELSLAB_API_KEY "
                "环境变量以启用图片生成。"
            )

    def _ensure_output_dir(self, research_id: str = "") -> Path:
        path = (
            self.output_dir / "images" / research_id
            if research_id
            else self.output_dir / "images"
        )
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _generate_filename(self, prompt: str, index: int = 0) -> str:
        prompt_hash = hashlib.md5(prompt.encode()).hexdigest()[:8]
        return f"img_{prompt_hash}_{index}.png"

    async def _download_image(self, url: str) -> bytes:
        """异步从 URL 下载图片。"""
        try:
            import aiohttp

            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                    resp.raise_for_status()
                    return await resp.read()
        except ImportError:
            # aiohttp 不可用时，回退到在线程中调用 requests
            import requests

            response = await asyncio.to_thread(requests.get, url, timeout=30)
            response.raise_for_status()
            return response.content

    async def _poll_for_result(self, request_id: str) -> List[str]:
        """轮询 fetch 端点，直到生成完成。"""
        try:
            import aiohttp

            for _ in range(MAX_POLL_ATTEMPTS):
                await asyncio.sleep(POLL_INTERVAL_SECONDS)
                async with aiohttp.ClientSession() as session:
                    async with session.post(
                        f"{FETCH_BASE_URL}/{request_id}",
                        json={"key": self.api_key},
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as resp:
                        body = await resp.json()
                        if body.get("status") == "success" and body.get("output"):
                            return body["output"]
                        if body.get("status") == "error":
                            raise RuntimeError(
                                body.get("messege", "ModelsLab 生成出错")
                            )
        except ImportError:
            import requests

            for _ in range(MAX_POLL_ATTEMPTS):
                await asyncio.sleep(POLL_INTERVAL_SECONDS)
                resp = await asyncio.to_thread(
                    requests.post,
                    f"{FETCH_BASE_URL}/{request_id}",
                    json={"key": self.api_key},
                    timeout=15,
                )
                body = resp.json()
                if body.get("status") == "success" and body.get("output"):
                    return body["output"]
                if body.get("status") == "error":
                    raise RuntimeError(body.get("messege", "ModelsLab 生成出错"))

        raise TimeoutError("ModelsLab 图片生成轮询超时。")

    async def generate_image(
        self,
        prompt: str,
        context: str = "",
        research_id: str = "",
        aspect_ratio: str = "1:1",
        num_images: int = 1,
        style: str = "dark",
    ) -> List[Dict[str, Any]]:
        """使用 ModelsLab 的文生图 API 生成图片。

        Args:
            prompt: 图片生成提示词。
            context: 附加上下文（会拼接到提示词后）。
            research_id: 用于组织输出目录的研究 ID。
            aspect_ratio: 忽略（ModelsLab 使用 width/height）。
            num_images: 要生成的图片数量（1–4）。
            style: 忽略（风格直接由提示词控制）。

        Returns:
            含 path、url、prompt 和 alt_text 键的字典列表。
        """
        if not self.api_key:
            logger.warning("未设置 ModelsLab API key，跳过图片生成。")
            return []

        output_path = self._ensure_output_dir(research_id)
        full_prompt = f"{prompt}. {context}" if context else prompt
        samples = min(max(1, num_images), 4)

        payload = {
            "key": self.api_key,
            "model_id": self.model_id,
            "prompt": full_prompt,
            "negative_prompt": "low quality, blurry, watermark, text, nsfw",
            "width": 768,
            "height": 512,
            "samples": samples,
            "num_inference_steps": 30,
            "guidance_scale": 7.5,
            "seed": -1,
            "safety_checker": "yes",
        }

        try:
            image_urls = await self._request_images(payload)
        except Exception as exc:
            logger.error(f"ModelsLab 图片生成失败：{exc}", exc_info=True)
            return []

        results = []
        for i, url in enumerate(image_urls[:num_images]):
            try:
                image_bytes = await self._download_image(url)
                filename = self._generate_filename(prompt, i)
                filepath = output_path / filename
                with open(filepath, "wb") as fh:
                    fh.write(image_bytes)

                absolute_path = filepath.resolve()
                web_url = (
                    f"/outputs/images/{research_id}/{filename}"
                    if research_id
                    else f"/outputs/images/{filename}"
                )
                results.append(
                    {
                        "path": str(absolute_path),
                        "url": web_url,
                        "absolute_url": str(absolute_path),
                        "prompt": prompt,
                        "alt_text": f"插图：{prompt[:120]}",
                    }
                )
                logger.info(f"ModelsLab 图片已保存至：{filepath}")
            except Exception as exc:
                logger.error(f"下载第 {i} 张图片失败：{exc}")

        return results

    async def _request_images(self, payload: Dict[str, Any]) -> List[str]:
        """向 text2img 端点发起 POST，并处理异步生成流程。"""
        try:
            import aiohttp

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    TEXT2IMG_URL,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    body = await resp.json()
        except ImportError:
            import requests

            body = await asyncio.to_thread(
                lambda: requests.post(TEXT2IMG_URL, json=payload, timeout=30).json()
            )

        if body.get("status") == "error":
            raise RuntimeError(body.get("messege", "ModelsLab API 出错"))

        if body.get("status") == "processing" and body.get("id"):
            return await self._poll_for_result(body["id"])

        return body.get("output", [])

    def is_available(self) -> bool:
        """若已配置 API key 则返回 True。"""
        return bool(self.api_key)

    @classmethod
    def from_config(cls, config) -> Optional["ModelsLabImageGeneratorProvider"]:
        """基于 Config 对象创建 ModelsLabImageGeneratorProvider。"""
        enabled = getattr(config, "IMAGE_GENERATION_ENABLED", False)
        provider = getattr(config, "IMAGE_GENERATION_PROVIDER", "google")
        if not enabled or provider != "modelslab":
            return None
        model = getattr(config, "IMAGE_GENERATION_MODEL", None)
        return cls(model_id=model or cls.DEFAULT_MODEL)
