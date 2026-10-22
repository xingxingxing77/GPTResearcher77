"""Deep Agents x GPT Researcher 示例。

在 LangChain Deep Agent 框架中把 GPT Researcher 作为研究引擎：
主智能体用 todo 规划，把各章节委派给拥有独立上下文的 researcher 子智能体，
将草稿落盘到文件系统，最后汇总成带引用的最终报告。
"""
