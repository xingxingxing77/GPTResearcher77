"use client";

import React, { useRef, useState } from "react";
import type { ChatBoxSettings, ResearchHistoryItem } from "@/types/data";
import {
  REPORT_SOURCE_OPTIONS,
  REPORT_TYPE_LABELS,
  REPORT_TYPE_OPTIONS,
  TONE_OPTIONS,
} from "@/config/researchOptions";
import DesktopDocuments from "./DesktopDocuments";
import OptionSelect from "@/components/common/OptionSelect";

interface DesktopHomeProps {
  promptValue: string;
  setPromptValue: (value: string) => void;
  onStart: (question: string) => void;
  loading: boolean;
  chatBoxSettings: ChatBoxSettings;
  setChatBoxSettings: React.Dispatch<React.SetStateAction<ChatBoxSettings>>;
}

const SUGGESTIONS = [
  "开源大模型如何选型？",
  "RAG 与长上下文的适用边界",
  "AI Agent 的落地路径与关键挑战",
];

const formatDate = (timestamp?: number) => {
  if (!timestamp) return "时间未记录";
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return "时间未记录";
  return `${date.getMonth() + 1}月${date.getDate()}日`;
};

const reportTypeLabel = (item: ResearchHistoryItem) => {
  const type = (item as ResearchHistoryItem & { report_type?: string }).report_type;
  if (!type) return "类型未记录";
  return REPORT_TYPE_LABELS[type] || type;
};

const TYPE_FILTER_OPTIONS = [
  { value: "all", label: "全部类型" },
  ...REPORT_TYPE_OPTIONS,
  { value: "__unknown", label: "类型未记录" },
];

const ArrowIcon = () => (
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
    <path d="M7 17 17 7M9 7h8v8" />
  </svg>
);

const CheckIcon = () => (
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
    <circle cx="12" cy="12" r="9" />
    <path d="m8.5 12 2.4 2.4 4.6-4.8" />
  </svg>
);

const TrashIcon = () => (
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
    <path d="M4 7h16M10 11v6M14 11v6" />
    <path d="M6 7l1 13h10l1-13M9 7V4h6v3" />
  </svg>
);

export default function DesktopHome({
  promptValue,
  setPromptValue,
  onStart,
  loading,
  chatBoxSettings,
  setChatBoxSettings,
}: DesktopHomeProps) {
  const composingRef = useRef(false);

  const updateSetting = (key: "report_type" | "report_source" | "tone", value: string) => {
    setChatBoxSettings((previous) => ({ ...previous, [key]: value }));
  };

  const start = () => {
    const question = promptValue.trim();
    if (!question || loading) return;
    onStart(question);
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !composingRef.current) {
      event.preventDefault();
      start();
    }
  };

  return (
    <>
      <div className="wd-home-grid">
        <div>
          <p className="wd-eyebrow">为好奇心，留出更大的空间</p>
          <h1 className="wd-title">
            从一个问题，
            <br />
            到完整洞见。
          </h1>
          <p className="wd-lead">
            让 AI 探索、交叉验证、梳理线索。
            <br />
            把纷繁的信息，变成有据可循的答案。
          </p>

          <form
            className="wd-prompt"
            onSubmit={(event) => {
              event.preventDefault();
              start();
            }}
          >
            <textarea
              value={promptValue}
              onChange={(event) => setPromptValue(event.target.value)}
              onKeyDown={handleKeyDown}
              onCompositionStart={() => {
                composingRef.current = true;
              }}
              onCompositionEnd={() => {
                composingRef.current = false;
              }}
              placeholder="今天，你想深入了解什么？"
              maxLength={1200}
              rows={4}
              aria-label="研究问题"
            />
            <div className="wd-prompt-bar">
              <OptionSelect
                label="研究类型"
                value={chatBoxSettings.report_type}
                options={REPORT_TYPE_OPTIONS}
                onChange={(next) => updateSetting("report_type", next)}
              />
              <OptionSelect
                label="研究来源"
                value={chatBoxSettings.report_source}
                options={REPORT_SOURCE_OPTIONS}
                onChange={(next) => updateSetting("report_source", next)}
              />
              <OptionSelect
                label="语气"
                value={chatBoxSettings.tone}
                options={TONE_OPTIONS}
                onChange={(next) => updateSetting("tone", next)}
              />
              <span className="wd-counter">{promptValue.length} / 1200 字</span>
              <button className="wd-start" type="submit" disabled={loading || !promptValue.trim()}>
                {loading ? "研究进行中…" : "开始研究"}
                <ArrowIcon />
              </button>
            </div>
            <p className="wd-hint">Ctrl / ⌘ + Enter 开始研究 · 参数可在「研究偏好」中调整</p>
          </form>

          {(chatBoxSettings.report_source === "local" || chatBoxSettings.report_source === "hybrid") && (
            <DesktopDocuments />
          )}

          <div className="wd-suggest">
            <span>试着探索</span>
            {SUGGESTIONS.map((suggestion) => (
              <button
                key={suggestion}
                className="wd-suggest-chip"
                type="button"
                onClick={() => setPromptValue(suggestion)}
              >
                {suggestion}
              </button>
            ))}
          </div>

          <div className="wd-trust">
            <span>多源交叉验证</span>
            <span>保留研究过程</span>
            <span>结论附带来路</span>
          </div>
        </div>

        <aside className="wd-sidecard" aria-label="研究工作台说明">
          <span className="wd-sidecard-label">
            <CheckIcon />
            研究工作台
          </span>
          <h2>
            从问题拆解，
            <br />
            到路径规划。
          </h2>
          <ul>
            <li>
              <CheckIcon />
              让每一步判断，有证据可查
            </li>
            <li>
              <CheckIcon />
              研究过程与来源完整保留
            </li>
            <li>
              <CheckIcon />
              一份清晰、可继续追问的报告
            </li>
          </ul>
          <div className="wd-sidecard-foot">
            写下你的问题，开始研究
            <span className="wd-sidecard-arrow">
              <ArrowIcon />
            </span>
          </div>
        </aside>
      </div>
    </>
  );
}

interface DesktopRecentProps {
  history: ResearchHistoryItem[];
  onSelectResearch: (id: string) => void;
  onDeleteResearch?: (id: string) => void;
}

export function DesktopRecent({ history, onSelectResearch, onDeleteResearch }: DesktopRecentProps) {
  const [showAll, setShowAll] = useState(false);
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");

  const filtered = history.filter((item) => {
    const matchesQuery = (item.question || "").toLowerCase().includes(query.trim().toLowerCase());
    const matchesType =
      typeFilter === "all"
        ? true
        : typeFilter === "__unknown"
          ? !item.report_type
          : item.report_type === typeFilter;
    return matchesQuery && matchesType;
  });
  const hasFilters = query.trim().length > 0 || typeFilter !== "all";
  const recent = showAll || hasFilters ? filtered : filtered.slice(0, 3);

  return (
    <section className="wd-recent" id="wd-recent" aria-label="最近研究">
      <div className="wd-recent-head">
        <h2>接着上次的思考。</h2>
        <span>最近研究</span>
        {history.length > 3 && !hasFilters && (
          <button className="wd-recent-more" type="button" onClick={() => setShowAll((value) => !value)}>
            {showAll ? "收起" : "全部记录"}
            <ArrowIcon />
          </button>
        )}
      </div>

      <div className="wd-history-tools">
        <input
          className="wd-history-search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="搜索研究记录"
          aria-label="搜索研究记录"
        />
        <OptionSelect
          label="按类型筛选"
          value={typeFilter}
          options={TYPE_FILTER_OPTIONS}
          onChange={setTypeFilter}
          className="wd-select--dark"
        />
      </div>

      <div className="wd-card-grid">
        {recent.length === 0 ? (
          <div className="wd-empty-card">
            {hasFilters ? "没有匹配的研究记录。" : "还没有研究记录。提交上方的问题后，结果会保存在这里。"}
          </div>
        ) : (
          recent.map((item) => (
            <div key={item.id} className="wd-recent-slot">
              <button
                className="wd-recent-card"
                type="button"
                onClick={() => onSelectResearch(item.id)}
                title={item.question}
              >
                <span className="wd-recent-card-top">
                  <span className="wd-recent-icon">
                    <CheckIcon />
                  </span>
                  <span>{formatDate(item.timestamp)}</span>
                </span>
                <span className="wd-recent-question">{item.question || "未命名研究"}</span>
                <span className="wd-recent-meta">
                  {reportTypeLabel(item)}
                  <span className="wd-dot">·</span>
                  研究报告
                  <span className="wd-recent-arrow">
                    <ArrowIcon />
                  </span>
                </span>
              </button>
              {onDeleteResearch && (
                <button
                  className="wd-recent-delete"
                  type="button"
                  aria-label={`删除《${item.question || "未命名研究"}》`}
                  onClick={() => {
                    if (window.confirm(`删除《${item.question || "未命名研究"}》？此操作不可撤销。`)) {
                      onDeleteResearch(item.id);
                    }
                  }}
                >
                  <TrashIcon />
                </button>
              )}
            </div>
          ))
        )}
      </div>

      <div className="wd-recent-foot">
        <span>让研究有深度，让答案有出处。</span>
        <span>白域 / 研究工作台</span>
      </div>
    </section>
  );
}
