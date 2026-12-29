
import asyncio
import base64
import hashlib
import os
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class ImageGeneratorProvider:
    
    GEMINI_IMAGE_MODELS = [
        "models/gemini-2.5-flash-image",
        "gemini-2.5-flash-image",
        "gemini-2.0-flash-exp-image-generation",
        "gemini-3-pro-image-preview",
    ]
    
    IMAGEN_MODELS = [
        "imagen-4.0-generate-001",
        "imagen-4.0-fast-generate-001",
        "imagen-4.0-ultra-generate-001",
    ]
    
    DEFAULT_MODEL = "models/gemini-2.5-flash-image"
    
    def __init__(
        self,
        model_name: Optional[str] = None,
        api_key: Optional[str] = None,
        output_dir: str = "outputs",
    ):
        self.model_name = model_name or self.DEFAULT_MODEL
        self.api_key = api_key or os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        self.output_dir = Path(output_dir)
        self._client = None
        
        self._is_imagen = any(m in self.model_name.lower() for m in ['imagen'])
        
        if not self.api_key:
            logger.warning(
                "未找到 Google API key。请设置 GOOGLE_API_KEY 或 GEMINI_API_KEY "
                "环境变量以启用图片生成。"
            )
    
    def _ensure_client(self):
        if self._client is None:
            try:
                from google import genai
                self._client = genai.Client(api_key=self.api_key)
                logger.info(f"已初始化图片生成，模型：{self.model_name}")
            except ImportError:
                raise ImportError(
                    "图片生成需要 google-genai 包。"
                    "安装命令：pip install google-genai"
                )
            except Exception as e:
                logger.error(f"初始化图片生成客户端失败：{e}")
                raise
    
    def _ensure_output_dir(self, research_id: str = "") -> Path:
        if research_id:
            output_path = self.output_dir / "images" / research_id
        else:
            output_path = self.output_dir / "images"
        output_path.mkdir(parents=True, exist_ok=True)
        return output_path
    
    def _generate_image_filename(self, prompt: str, index: int = 0) -> str:
        prompt_hash = hashlib.md5(prompt.encode()).hexdigest()[:8]
        return f"img_{prompt_hash}_{index}.png"
    
    def _crop_to_landscape(self, image_bytes: bytes, target_ratio: float = 16/9) -> bytes:
        try:
            from PIL import Image
            import io
            
            img = Image.open(io.BytesIO(image_bytes))
            width, height = img.size
            
            if width / height >= target_ratio:
                return image_bytes
            
            new_height = int(width / target_ratio)
            
            top = (height - new_height) // 2
            bottom = top + new_height
            
            cropped = img.crop((0, top, width, bottom))
            
            output = io.BytesIO()
            cropped.save(output, format='PNG', optimize=True)
            output.seek(0)
            
            logger.info(f"已将图片从 {width}x{height} 裁切为 {width}x{new_height}（横向）")
            return output.getvalue()
            
        except ImportError:
            logger.warning("PIL 不可用，无法裁切图片，返回原图")
            return image_bytes
        except Exception as e:
            logger.warning(f"将图片裁切为横向失败：{e}")
            return image_bytes
    
    def _build_enhanced_prompt(self, prompt: str, context: str = "", style: str = "dark") -> str:
        if style == "dark":
            style_instructions = """
STYLE REQUIREMENTS - DARK MODE THEME:
- Dark background (#0d1117 or similar deep charcoal/navy)
- Primary accent color: Teal/Cyan (#14b8a6, #0d9488)
- Secondary colors: Slate grays (#374151, #4b5563), subtle purple accents
- Glowing, neon-like effects for highlights and important elements
- Modern, tech-forward, futuristic aesthetic
- Clean lines with subtle gradients
- High contrast elements that pop against dark background
- Sleek, minimalist design with visual depth
- Icons and diagrams with luminous teal outlines
- Professional infographic style suitable for tech/research context"""
        elif style == "light":
            style_instructions = """
STYLE REQUIREMENTS - LIGHT MODE:
- Clean white or light gray background
- Primary colors: Deep blue (#1e40af), teal (#0d9488)
- Professional, corporate aesthetic
- Subtle shadows for depth
- High readability with dark text elements
- Modern flat design with occasional gradients"""
        else:
            style_instructions = """
STYLE REQUIREMENTS - PROFESSIONAL:
- Sophisticated color palette (teals, blues, grays)
- Clean, modern design
- High contrast for readability
- Professional infographic style"""

        styled_prompt = f"""Create a professional, high-quality illustration for a research report.

SUBJECT: {prompt}

{style_instructions}

TECHNICAL REQUIREMENTS:
- No text, labels, or watermarks in the image
- Clear visual hierarchy
- Well-balanced composition
- Suitable for both digital viewing and printing
- Vector-style or clean photorealistic rendering
- Resolution and detail appropriate for report embedding

AVOID:
- Cartoonish or childish styles
- Cluttered or busy designs  
- Bright white backgrounds (for dark mode)
- Low quality or pixelated elements
- Generic stock photo aesthetics"""

        if context:
            styled_prompt += f"\n\nRESEARCH CONTEXT: {context[:300]}"
        
        return styled_prompt
    
    async def generate_image(
        self,
        prompt: str,
        context: str = "",
        research_id: str = "",
        aspect_ratio: str = "1:1",
        num_images: int = 1,
        style: str = "dark",
    ) -> List[Dict[str, Any]]:
        if not self.api_key:
            logger.warning("未配置用于图片生成的 API key")
            return []
        
        self._ensure_client()
        output_path = self._ensure_output_dir(research_id)
        
        logger.info(f"正在构建图片提示词，风格：{style}")
        full_prompt = self._build_enhanced_prompt(prompt, context, style)
        logger.debug(f"完整提示词（前 500 字符）：{full_prompt[:500]}")
        
        try:
            if self._is_imagen:
                return await self._generate_with_imagen(full_prompt, output_path, num_images, aspect_ratio, research_id)
            else:
                return await self._generate_with_gemini(full_prompt, output_path, num_images, research_id, prompt)
        except Exception as e:
            logger.error(f"图片生成失败：{e}", exc_info=True)
            return []
    
    async def _generate_with_gemini(
        self,
        full_prompt: str,
        output_path: Path,
        num_images: int,
        research_id: str,
        original_prompt: str,
    ) -> List[Dict[str, Any]]:
        generated_images = []
        
        for i in range(num_images):
            try:
                response = await asyncio.to_thread(
                    self._client.models.generate_content,
                    model=self.model_name,
                    contents=full_prompt,
                )
                
                if response.candidates:
                    candidate = response.candidates[0]
                    if candidate.content and candidate.content.parts:
                        logger.debug(f"响应包含 {len(candidate.content.parts)} 个 part")
                        for idx, part in enumerate(candidate.content.parts):
                            has_inline = hasattr(part, 'inline_data') and part.inline_data
                            has_text = hasattr(part, 'text') and part.text
                            logger.debug(f"第 {idx} 部分：inline_data={has_inline}，text={has_text}")
                
                if response.candidates and response.candidates[0].content.parts:
                    for part in response.candidates[0].content.parts:
                        if hasattr(part, 'inline_data') and part.inline_data:
                            image_data = part.inline_data.data
                            mime_type = getattr(part.inline_data, 'mime_type', 'image/png')
                            
                            ext = 'png' if 'png' in mime_type else 'jpg'
                            filename = self._generate_image_filename(original_prompt, i)
                            filepath = output_path / filename
                            
                            if isinstance(image_data, str):
                                image_bytes = base64.b64decode(image_data)
                            else:
                                image_bytes = image_data
                            
                            
                            with open(filepath, 'wb') as f:
                                f.write(image_bytes)
                            
                            absolute_path = filepath.resolve()
                            web_url = f"/outputs/images/{research_id}/{filename}" if research_id else f"/outputs/images/{filename}"
                            
                            generated_images.append({
                                "path": str(absolute_path),
                                "url": web_url,
                                "absolute_url": str(absolute_path),
                                "prompt": original_prompt,
                                "alt_text": self._generate_alt_text(original_prompt),
                            })
                            
                            logger.info(f"生成的图片已保存至：{filepath}")
                            break
                    else:
                        for part in response.candidates[0].content.parts:
                            if hasattr(part, 'text') and part.text:
                                logger.warning(f"模型返回了文本而不是图片：{part.text[:200]}")
                                break
                            
            except Exception as e:
                logger.error(f"生成第 {i} 张图片时出错：{e}", exc_info=True)
                continue
        
        return generated_images
    
    async def _generate_with_imagen(
        self,
        full_prompt: str,
        output_path: Path,
        num_images: int,
        aspect_ratio: str,
        research_id: str,
    ) -> List[Dict[str, Any]]:
        from google.genai import types
        
        generated_images = []
        
        try:
            response = await asyncio.to_thread(
                self._client.models.generate_images,
                model=self.model_name,
                prompt=full_prompt,
                config=types.GenerateImagesConfig(
                    number_of_images=num_images,
                    aspect_ratio=aspect_ratio,
                ),
            )
            
            if response and response.generated_images:
                for i, gen_image in enumerate(response.generated_images):
                    filename = self._generate_image_filename(full_prompt, i)
                    filepath = output_path / filename
                    
                    if hasattr(gen_image, 'image') and hasattr(gen_image.image, 'image_bytes'):
                        image_bytes = gen_image.image.image_bytes
                    elif hasattr(gen_image, 'image_bytes'):
                        image_bytes = gen_image.image_bytes
                    else:
                        logger.warning("无法提取图片字节")
                        continue
                    
                    with open(filepath, 'wb') as f:
                        f.write(image_bytes)
                    
                    absolute_path = filepath.resolve()
                    web_url = f"/outputs/images/{research_id}/{filename}" if research_id else f"/outputs/images/{filename}"
                    
                    generated_images.append({
                        "path": str(absolute_path),
                        "url": web_url,
                        "absolute_url": str(absolute_path),
                        "prompt": full_prompt,
                        "alt_text": self._generate_alt_text(full_prompt),
                    })
                    
                    logger.info(f"生成的图片已保存至：{filepath}")
                    
        except Exception as e:
            logger.error(f"Imagen 生成失败：{e}", exc_info=True)
        
        return generated_images
    
    def _generate_alt_text(self, prompt: str) -> str:
        clean_prompt = prompt.replace('\n', ' ').strip()
        if len(clean_prompt) > 120:
            clean_prompt = clean_prompt[:117] + "..."
        return f"插图：{clean_prompt}"
    
    def is_available(self) -> bool:
        if not self.api_key:
            return False
        try:
            self._ensure_client()
            return True
        except Exception as e:
            logger.warning(f"图片生成不可用：{e}")
            return False
    
    @classmethod
    def from_config(cls, config) -> Optional["ImageGeneratorProvider"]:
        model = getattr(config, 'image_generation_model', None)
        enabled = getattr(config, 'image_generation_enabled', False)
        
        if not enabled:
            return None
        
        return cls(model_name=model or cls.DEFAULT_MODEL)
