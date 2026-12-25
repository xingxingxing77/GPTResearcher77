"""研究流程组件（stages）。

本包内的类是报告生产流水线的各道工序，构造时统一接收 GPTResearcher 实例，
并把产出写回该实例的属性。这里的组件与 Claude Skill / SKILL.md 那种「技能模板」
无关——技能模板位于仓库根目录的 skills/。

上下文检索与筛选自 M3 起由 gpt_researcher.context 承担
（原 ContextManager / SourceCurator 已收编为 context.selectors）。
"""

from .research_conductor import ResearchConductor
from .report_writer import ReportGenerator
from .browser import BrowserManager
from .image_generator import ImageGenerator

__all__ = [
    'ResearchConductor',
    'ReportGenerator',
    'BrowserManager',
    'ImageGenerator',
]
