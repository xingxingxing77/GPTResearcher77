
import asyncio
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from ..events import EventKind, get_event_bus_for
from ..llm_provider.image import ImageGeneratorProvider, ModelsLabImageGeneratorProvider
from ..tools.model_gateway import ModelGateway, ModelTier

logger = logging.getLogger(__name__)


class ImageGenerator:
    
    def __init__(self, researcher):
        self.researcher = researcher
        self.cfg = researcher.cfg
        self.image_provider = None
        self.max_images = getattr(self.cfg, 'image_generation_max_images', 3)
        self.generated_images: List[Dict[str, Any]] = []
        
        self._init_provider()
    
    def _init_provider(self):
        try:
            enabled = getattr(self.cfg, 'IMAGE_GENERATION_ENABLED', False)
            if not enabled:
                return
            provider_name = getattr(self.cfg, 'IMAGE_GENERATION_PROVIDER', 'google')
            model = getattr(self.cfg, 'IMAGE_GENERATION_MODEL', None)
            if provider_name == 'modelslab':
                provider = ModelsLabImageGeneratorProvider(model_id=model)
            else:
                provider = ImageGeneratorProvider(model_name=model)
            if provider.is_available():
                self.image_provider = provider
                logger.info(f"图片生成提供商已初始化：{provider_name}")
            else:
                logger.warning(f"图片生成提供商“{provider_name}”不可用（缺少 API key？）")
        except Exception as e:
            logger.error(f"初始化图片提供商失败：{e}")
            self.image_provider = None

    def is_enabled(self) -> bool:
        return self.image_provider is not None and self.image_provider.is_available()

    async def plan_and_generate_images(
        self,
        context: str,
        query: str,
        research_id: str = "",
    ) -> List[Dict[str, Any]]:
        if not self.is_enabled():
            logger.info("图片生成未启用，跳过预生成")
            return []

        events = get_event_bus_for(self.researcher)
        events.progress(
            "image_planning", "🎨 正在分析研究上下文，寻找可视化机会……"
        )

        image_concepts = await self._plan_image_concepts(context, query)
        
        if not image_concepts:
            logger.info("未发现适合可视化的机会")
            return []

        events.progress(
            "image_concepts_identified",
            f"🖼️ 已识别 {len(image_concepts)} 个可视化概念，正在生成图片……",
        )
        
        image_style = getattr(self.cfg, 'image_generation_style', 'dark')
        
        async def generate_single_image(concept: Dict[str, Any], index: int) -> Optional[Dict[str, Any]]:
            try:
                events.progress(
                    "image_generating",
                    f"🖼️ 正在生成图片 {index + 1}/{len(image_concepts)}：{concept['title'][:50]}……",
                )

                images = await self.image_provider.generate_image(
                    prompt=concept['prompt'],
                    context=concept.get('context', ''),
                    research_id=research_id,
                    num_images=1,
                    style=image_style,
                )
                
                if images:
                    image_info = images[0]
                    image_info['title'] = concept['title']
                    image_info['section_hint'] = concept.get('section_hint', '')
                    return image_info
                    
            except Exception as e:
                logger.error(f"为“{concept['title']}”生成图片失败：{e}")
            return None
        
        tasks = [generate_single_image(concept, i) for i, concept in enumerate(image_concepts)]
        results = await asyncio.gather(*tasks)
        
        generated_images = [img for img in results if img is not None]
        self.generated_images = generated_images
        
        if generated_images:
            events.progress(
                "images_ready",
                f"✅ {len(generated_images)} 张图片已准备好嵌入报告",
            )
        else:
            events.progress("images_failed", "⚠️ 未能生成任何图片")

        return generated_images

    async def _plan_image_concepts(
        self,
        context: str,
        query: str,
    ) -> List[Dict[str, Any]]:
        max_context_length = 6000
        truncated_context = context[:max_context_length] if len(context) > max_context_length else context
        
        planning_prompt = f"""分析以下研究上下文，找出 2-3 个最适合用专业图表或信息图表达的概念。

研究查询：{query}

研究上下文：
{truncated_context}

对每个可视化机会，请提供：
1. title：简短、描述性的标题（例如“系统架构”“对比图”）
2. prompt：详细的图片生成提示词，说明要可视化的内容、布局和关键元素（至少 30 个词）
3. section_hint：该图片与报告中的哪个章节相关

重点关注：
- 架构/系统图
- 流程与工作流
- 对比图
- 数据可视化
- 概念插图

重要：只返回有效的 JSON 数组。不要 markdown，不要解释。

输出示例：
[
  {{
    "title": "系统架构概览",
    "prompt": "一张分层架构图：顶部是前端应用，连接到中间的 API 网关，再路由到底部微服务。使用简洁的方块和连接箭头，现代技术风格。",
    "section_hint": "架构"
  }}
]

以 JSON 数组返回 2-3 个可视化概念："""

        try:
            gateway = ModelGateway(self.cfg, events=None)
            outcome = await gateway.text(
                ModelTier.FAST,
                [
                    {"role": "system", "content": "你是一名可视化专家。只返回有效的 JSON 数组。"},
                    {"role": "user", "content": planning_prompt}
                ],
                purpose="images.plan",
                model=self.cfg.fast_llm_model,
                temperature=0.4,
                llm_provider=self.cfg.fast_llm_provider,
                llm_kwargs=self.cfg.llm_kwargs,
                cost_callback=self.researcher.add_costs,
            )
            if not outcome.ok:
                logger.error(
                    f"图片规划过程中出错：{outcome.error_type or outcome.reason}"
                )
                return []

            response = outcome.text.strip()
            if response.startswith("```"):
                response = re.sub(r'^```(?:json)?\n?', '', response)
                response = re.sub(r'\n?```$', '', response)
            
            concepts = json.loads(response)
            
            valid_concepts = []
            for concept in concepts[:self.max_images]:
                if isinstance(concept, dict) and 'title' in concept and 'prompt' in concept:
                    valid_concepts.append(concept)
            
            logger.info(f"已规划 {len(valid_concepts)} 个图片概念")
            return valid_concepts
            
        except json.JSONDecodeError as e:
            logger.error(f"解析图片规划响应失败：{e}")
            return []
        except Exception as e:
            logger.error(f"图片规划过程中出错：{e}")
            return []

    async def analyze_report_for_images(
        self,
        report: str,
        query: str,
    ) -> List[Dict[str, Any]]:
        if not self.is_enabled():
            return []
        
        sections = self._extract_sections(report)
        
        if not sections:
            logger.warning("报告中没有可供图片分析的章节")
            return []
        
        try:
            analysis_prompt = self._build_analysis_prompt(query, sections)
            
            gateway = ModelGateway(self.cfg, events=None)
            outcome = await gateway.text(
                ModelTier.FAST,
                [
                    {"role": "system", "content": "你是一名擅长判断哪些内容适合配图的专家。"},
                    {"role": "user", "content": analysis_prompt},
                ],
                purpose="images.generate",
                model=self.cfg.fast_llm_model,
                temperature=0.3,
                llm_provider=self.cfg.fast_llm_provider,
                stream=False,
                websocket=None,
                llm_kwargs=self.cfg.llm_kwargs,
            )
            if not outcome.ok:
                logger.error(
                    f"分析报告以生成图片时出错：{outcome.error_type or outcome.reason}"
                )
                return []
            response = outcome.text

            image_suggestions = self._parse_analysis_response(response, sections)
            return image_suggestions[:self.max_images]
            
        except Exception as e:
            logger.error(f"分析报告以生成图片时出错：{e}")
            return []
    
    def _extract_sections(self, report: str) -> List[Dict[str, Any]]:
        sections = []
        lines = report.split('\n')
        current_section = None
        current_content = []
        section_start = 0
        
        for i, line in enumerate(lines):
            header_match = re.match(r'^(#{2,3})\s+(.+)$', line)
            
            if header_match:
                if current_section:
                    sections.append({
                        "header": current_section,
                        "content": '\n'.join(current_content).strip(),
                        "start_line": section_start,
                        "end_line": i - 1,
                    })
                
                current_section = header_match.group(2)
                current_content = []
                section_start = i
            elif current_section:
                current_content.append(line)
        
        if current_section:
            sections.append({
                "header": current_section,
                "content": '\n'.join(current_content).strip(),
                "start_line": section_start,
                "end_line": len(lines) - 1,
            })
        
        return sections
    
    def _build_analysis_prompt(
        self,
        query: str,
        sections: List[Dict[str, Any]],
    ) -> str:
        sections_text = "\n\n".join([
            f"### 章节 {i+1}：{s['header']}\n{s['content'][:500]}……"
            for i, s in enumerate(sections)
        ])
        
        return f"""分析以下研究报告章节，找出最适合配图或示意图的 {self.max_images} 个章节。

研究主题：{query}

报告章节：
{sections_text}

对每个推荐章节，请提供：
1. 章节编号（从 1 开始）
2. 一段具体、详细的图片提示词，用于生成有信息量的插图
3. 简要说明该章节为何适合可视化

重要：
- 选择真正能通过视觉表达帮助理解的章节
- 聚焦概念、流程、对比或数据等天然适合可视化的内容
- 避免纯文字分析或结论章节
- 图片提示词要足够具体，能够生成相关且专业的插图
- 不要为引言或结论章节建议图片

请按以下 JSON 格式回复：
{{
    "suggestions": [
        {{
            "section_number": 1,
            "section_header": "章节标题",
            "image_prompt": "用于生成有信息量插图的详细提示词……",
            "reason": "该章节适合可视化的原因"
        }}
    ]
}}

只返回 JSON，不要附加任何文本。"""
    
    def _parse_analysis_response(
        self,
        response: str,
        sections: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if not json_match:
                logger.warning("分析响应中未找到 JSON")
                return []
            
            data = json.loads(json_match.group())
            suggestions = data.get("suggestions", [])
            
            enriched = []
            for s in suggestions:
                section_num = s.get("section_number", 0) - 1
                if 0 <= section_num < len(sections):
                    section = sections[section_num]
                    enriched.append({
                        "section_header": section["header"],
                        "section_content": section["content"][:1000],
                        "image_prompt": s.get("image_prompt", ""),
                        "reason": s.get("reason", ""),
                        "insert_after_line": section["start_line"],
                    })
            
            return enriched
            
        except json.JSONDecodeError as e:
            logger.error(f"解析分析 JSON 失败：{e}")
            return []
    
    async def generate_images_for_report(
        self,
        report: str,
        query: str,
        research_id: str = "",
    ) -> Tuple[str, List[Dict[str, Any]]]:
        if not self.is_enabled():
            logger.info("图片生成未启用，跳过")
            return report, []

        events = get_event_bus_for(self.researcher)
        events.progress(
            "image_generation_start", "🎨 正在分析报告，寻找图片生成机会……"
        )

        suggestions = await self.analyze_report_for_images(report, query)
        
        if not suggestions:
            logger.info("未识别出适合生成图片的章节")
            events.progress("image_generation_skip", "📝 未发现适合配图的章节")
            return report, []

        events.progress(
            "image_generation_analyzing",
            f"🔍 发现 {len(suggestions)} 个适合配图的章节",
        )

        generated_images = []
        for i, suggestion in enumerate(suggestions):
            events.progress(
                "image_generating",
                f"🖼️ 正在生成图片 {i+1}/{len(suggestions)}：{suggestion['section_header'][:50]}……",
            )
            
            try:
                images = await self.image_provider.generate_image(
                    prompt=suggestion["image_prompt"],
                    context=suggestion["section_content"],
                    research_id=research_id,
                    num_images=1,
                )
                
                if images:
                    image_info = images[0]
                    image_info["section_header"] = suggestion["section_header"]
                    generated_images.append(image_info)
                    
                    events.progress(
                        "image_generated",
                        f"✅ 已为“{suggestion['section_header'][:50]}”生成图片",
                    )
            except Exception as e:
                logger.error(f"为章节“{suggestion['section_header']}”生成图片失败：{e}")
                events.progress(
                    "image_generation_error",
                    f"⚠️ 生成图片失败：{str(e)[:100]}",
                )

        if generated_images:
            report = self._embed_images_in_report(report, generated_images, suggestions)
            self.generated_images = generated_images

            events.progress(
                "image_generation_complete",
                f"🎉 已成功生成并嵌入 {len(generated_images)} 张图片",
            )

            events.emit(
                EventKind.IMAGES,
                "inline_images",
                json.dumps([{"url": img["url"], "alt": img["alt_text"]} for img in generated_images]),
                data=generated_images,
                verbose_only=True,
                frontend_type="generated_images",
            )

        return report, generated_images
    
    def _embed_images_in_report(
        self,
        report: str,
        images: List[Dict[str, Any]],
        suggestions: List[Dict[str, Any]],
    ) -> str:
        lines = report.split('\n')
        
        section_to_image = {}
        for img, sug in zip(images, suggestions):
            section_to_image[sug["section_header"]] = img
        
        modified_lines = []
        i = 0
        while i < len(lines):
            line = lines[i]
            modified_lines.append(line)
            
            header_match = re.match(r'^(#{2,3})\s+(.+)$', line)
            if header_match:
                header_text = header_match.group(2)
                if header_text in section_to_image:
                    img = section_to_image[header_text]
                    image_markdown = f"\n![{img['alt_text']}]({img['url']})\n"
                    modified_lines.append(image_markdown)
            
            i += 1
        
        return '\n'.join(modified_lines)
    
    def get_generated_images(self) -> List[Dict[str, Any]]:
        return self.generated_images

    async def process_image_placeholders(
        self,
        report: str,
        query: str,
        research_id: str = "",
    ) -> Tuple[str, List[Dict[str, Any]]]:
        if not self.is_enabled():
            report = re.sub(r'\[IMAGE:\s*[^\]]+\]', '', report)
            return report, []
        
        placeholder_pattern = r'\[IMAGE:\s*([^\]]+)\]'
        placeholders = list(re.finditer(placeholder_pattern, report))
        
        if not placeholders:
            logger.info("报告中未找到图片占位符")
            return report, []
        
        placeholders = placeholders[:self.max_images]
        
        events = get_event_bus_for(self.researcher)
        events.progress(
            "image_placeholders_found",
            f"🎨 发现 {len(placeholders)} 个待处理的图片占位符",
        )

        generated_images = []
        replacements = []
        
        for i, match in enumerate(placeholders):
            image_description = match.group(1).strip()
            original_text = match.group(0)

            events.progress(
                "image_generating",
                f"🖼️ 正在生成图片 {i+1}/{len(placeholders)}：{image_description[:60]}……",
            )
            
            try:
                image_style = getattr(self.cfg, 'image_generation_style', 'dark')
                logger.info(f"使用图片风格：{image_style}")
                
                images = await self.image_provider.generate_image(
                    prompt=image_description,
                    context=query,
                    research_id=research_id,
                    num_images=1,
                    style=image_style,
                )
                
                if images:
                    image_info = images[0]
                    image_info["description"] = image_description
                    generated_images.append(image_info)
                    
                    markdown_image = f"\n\n![{image_info['alt_text']}]({image_info['url']})\n\n"
                    replacements.append((original_text, markdown_image))
                    
                    events.progress(
                        "image_generated",
                        f"✅ 已生成：{image_description[:40]}……",
                    )
                else:
                    replacements.append((original_text, ""))
                    logger.warning(f"未能为以下内容生成图片：{image_description[:50]}")
                    
            except Exception as e:
                logger.error(f"为“{image_description[:50]}”生成图片失败：{e}")
                replacements.append((original_text, ""))

                events.progress(
                    "image_generation_error",
                    f"⚠️ 生成失败：{str(e)[:80]}",
                )

        modified_report = report
        for original, replacement in replacements:
            modified_report = modified_report.replace(original, replacement, 1)
        
        self.generated_images = generated_images
        
        if generated_images:
            events.progress(
                "image_generation_complete",
                f"🎉 已成功生成 {len(generated_images)} 张内嵌图片",
            )

            events.emit(
                EventKind.IMAGES,
                "inline_images",
                json.dumps([{"url": img["url"], "alt": img["alt_text"]} for img in generated_images]),
                data=generated_images,
                verbose_only=True,
                frontend_type="generated_images",
            )

        return modified_report, generated_images
