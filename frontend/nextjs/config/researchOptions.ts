export interface ResearchOption {
  value: string;
  label: string;
  description?: string;
}

export const REPORT_TYPE_OPTIONS: ResearchOption[] = [
  { value: "research_report", label: "摘要研究", description: "快速概览" },
  { value: "deep", label: "深度研究", description: "多轮深入" },
  { value: "detailed_report", label: "详细研究", description: "更长篇幅" },
  { value: "multi_agents", label: "多智能体", description: "协作研究" },
];

export const REPORT_SOURCE_OPTIONS: ResearchOption[] = [
  { value: "web", label: "互联网", description: "公开网络来源" },
  { value: "local", label: "我的文档", description: "服务端文档库" },
  { value: "hybrid", label: "混合来源", description: "文档 + 网络" },
];

export const TONE_OPTIONS: ResearchOption[] = [
  { value: "Objective", label: "客观分析" },
  { value: "Formal", label: "学术风格" },
  { value: "Analytical", label: "分析型" },
  { value: "Persuasive", label: "说服" },
  { value: "Informative", label: "信息性" },
  { value: "Explanatory", label: "解释性" },
  { value: "Descriptive", label: "描述性" },
  { value: "Critical", label: "批判性" },
  { value: "Comparative", label: "比较" },
  { value: "Speculative", label: "推测" },
  { value: "Reflective", label: "反思" },
  { value: "Narrative", label: "叙事" },
  { value: "Humorous", label: "幽默" },
  { value: "Optimistic", label: "乐观" },
  { value: "Pessimistic", label: "悲观" },
  { value: "Simple", label: "通俗易懂" },
  { value: "Casual", label: "轻松随意" },
];

export const REPORT_TYPE_LABELS: Record<string, string> = Object.fromEntries(
  REPORT_TYPE_OPTIONS.map((option) => [option.value, option.label])
);

export const REPORT_SOURCE_LABELS: Record<string, string> = Object.fromEntries(
  REPORT_SOURCE_OPTIONS.map((option) => [option.value, option.label])
);

export const TONE_LABELS: Record<string, string> = Object.fromEntries(
  TONE_OPTIONS.map((option) => [option.value, option.label])
);

export const isKnownReportType = (value: string) =>
  REPORT_TYPE_OPTIONS.some((option) => option.value === value);

export const isKnownReportSource = (value: string) =>
  REPORT_SOURCE_OPTIONS.some((option) => option.value === value);

export const isKnownTone = (value: string) =>
  TONE_OPTIONS.some((option) => option.value === value);

export const isKnownLayout = (value: string) =>
  value === "copilot" || value === "research" || value === "traditional";

import type { ChatBoxSettings } from "@/types/data";

export const DEFAULT_CHAT_BOX_SETTINGS: ChatBoxSettings = {
  report_type: "research_report",
  report_source: "web",
  tone: "Objective",
  domains: [],
  defaultReportType: "research_report",
  layoutType: "copilot",
  mcp_enabled: false,
  mcp_configs: [],
  mcp_strategy: "fast",
};

export const normalizeChatBoxSettings = (input: unknown): ChatBoxSettings => {
  const source = input && typeof input === "object" ? (input as Partial<ChatBoxSettings>) : {};
  const merged: ChatBoxSettings = {
    ...DEFAULT_CHAT_BOX_SETTINGS,
    ...source,
    domains: Array.isArray(source.domains) ? source.domains : [],
    mcp_configs: Array.isArray(source.mcp_configs) ? source.mcp_configs : [],
  };
  if (!isKnownReportType(merged.report_type)) merged.report_type = DEFAULT_CHAT_BOX_SETTINGS.report_type;
  if (!isKnownReportSource(merged.report_source)) merged.report_source = DEFAULT_CHAT_BOX_SETTINGS.report_source;
  if (!isKnownTone(merged.tone)) merged.tone = DEFAULT_CHAT_BOX_SETTINGS.tone;
  if (!isKnownLayout(merged.layoutType)) merged.layoutType = DEFAULT_CHAT_BOX_SETTINGS.layoutType;
  return merged;
};
