"use client";

import React, { useState } from "react";
import OptionSelect from "../common/OptionSelect";
import {
  REPORT_SOURCE_OPTIONS,
  REPORT_TYPE_LABELS,
  REPORT_TYPE_OPTIONS,
  TONE_LABELS,
  TONE_OPTIONS,
} from "@/config/researchOptions";
import type { ChatBoxSettings, ResearchHistoryItem } from "@/types/data";
import "./mobile-domain.css";

interface MobileHomeProps {
  promptValue: string;
  setPromptValue: (value: string) => void;
  onStart: (question: string) => void;
  loading: boolean;
  chatBoxSettings: ChatBoxSettings;
  setChatBoxSettings: React.Dispatch<React.SetStateAction<ChatBoxSettings>>;
  history: ResearchHistoryItem[];
  onSelectResearch: (id: string) => void;
}

const SUGGESTIONS = [
  "开源大模型如何选型？",
  "RAG 与长上下文的适用边界",
  "AI Agent 的落地路径与关键挑战",
];

const formatDay = (timestamp?: number) => {
  if (!timestamp) return "时间未记录";
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return "时间未记录";
  return `${date.getMonth() + 1}月${date.getDate()}日`;
};

const CloseIcon = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true">
    <path d="M18 6 6 18M6 6l12 12" />
  </svg>
);

export default function MobileHome({
  promptValue,
  setPromptValue,
  onStart,
  loading,
  chatBoxSettings,
  setChatBoxSettings,
  history,
  onSelectResearch,
}: MobileHomeProps) {
  const [paramsOpen, setParamsOpen] = useState(false);

  const updateSetting = (patch: Partial<ChatBoxSettings>) => {
    setChatBoxSettings((prev) => ({ ...prev, ...patch }));
  };

  const typeLabel = REPORT_TYPE_LABELS[chatBoxSettings.report_type] || chatBoxSettings.report_type;
  const sourceLabel =
    REPORT_SOURCE_OPTIONS.find((option) => option.value === chatBoxSettings.report_source)?.label ||
    chatBoxSettings.report_source;
  const toneLabel = TONE_LABELS[chatBoxSettings.tone] || chatBoxSettings.tone;
  const trimmed = promptValue.trim();
  const recent = history.slice(0, 5);

  const submit = () => {
    if (!trimmed || loading) return;
    onStart(trimmed);
  };

  return (
    <>
      <div className="wm-hero">
        <p className="wm-eyebrow">为好奇心，留出更大的空间</p>
        <h2 className="wm-h1">
          从一个问题，
          <br />
          到完整洞见。
        </h2>
      </div>

      <form
        className="wm-composer"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <textarea
          value={promptValue}
          onChange={(event) => setPromptValue(event.target.value)}
          placeholder="今天，你想深入了解什么？"
          maxLength={1200}
          rows={2}
          aria-label="研究问题"
        />
        <div className="wm-composer-row">
          <button className="wm-parampill" type="button" onClick={() => setParamsOpen(true)}>
            <span>
              {typeLabel} · {sourceLabel} · {toneLabel}
            </span>
            <span className="wm-caret" />
          </button>
          <button className="wm-start" type="submit" disabled={loading || !trimmed}>
            {loading ? "研究进行中…" : "开始研究"}
          </button>
        </div>
      </form>

      <div className="wm-suggest">
        <p className="wm-label">试着探索</p>
        <div className="wm-suggest-row">
          {SUGGESTIONS.map((suggestion) => (
            <button key={suggestion} type="button" onClick={() => setPromptValue(suggestion)}>
              {suggestion}
            </button>
          ))}
        </div>
      </div>

      <section className="wm-section" aria-label="最近研究">
        <p className="wm-label">最近研究</p>
        {recent.length === 0 ? (
          <p className="wm-empty">尚无研究记录。提交第一个问题后，这里会保留你的研究。</p>
        ) : (
          recent.map((item) => (
            <button key={item.id} className="wm-card" type="button" onClick={() => onSelectResearch(item.id)}>
              <p className="wm-card-t">{item.question || "未命名研究"}</p>
              <p className="wm-card-m">
                {REPORT_TYPE_LABELS[item.report_type || ""] || "类型未记录"} · {formatDay(item.timestamp)}
              </p>
            </button>
          ))
        )}
      </section>

      <p className="wm-foot-note">让研究有深度，让答案有出处。</p>

      {paramsOpen && (
        <div className="wm-veil" onClick={() => setParamsOpen(false)}>
          <div className="wm-sheet" onClick={(event) => event.stopPropagation()} role="dialog" aria-label="研究参数">
            <div className="wm-sheet-head">
              <h2>研究参数</h2>
              <span className="wm-spacer" />
              <button className="wm-icon" type="button" onClick={() => setParamsOpen(false)} aria-label="关闭">
                <CloseIcon />
              </button>
            </div>
            <div className="wm-sheet-body">
              <p className="wm-label">改动只作用于下一次研究；取值与桌面同源。</p>
              <div className="wm-field">
                <span className="wm-field-label">研究类型</span>
                <OptionSelect
                  label="研究类型"
                  value={chatBoxSettings.report_type}
                  options={REPORT_TYPE_OPTIONS}
                  onChange={(value) => updateSetting({ report_type: value })}
                  className="wd-select--block"
                  withDescription
                />
              </div>
              <div className="wm-field">
                <span className="wm-field-label">研究来源</span>
                <OptionSelect
                  label="研究来源"
                  value={chatBoxSettings.report_source}
                  options={REPORT_SOURCE_OPTIONS}
                  onChange={(value) => updateSetting({ report_source: value })}
                  className="wd-select--block"
                  withDescription
                />
              </div>
              <div className="wm-field">
                <span className="wm-field-label">语气</span>
                <OptionSelect
                  label="语气"
                  value={chatBoxSettings.tone}
                  options={TONE_OPTIONS}
                  onChange={(value) => updateSetting({ tone: value })}
                  className="wd-select--block"
                />
              </div>
              <button className="wm-done" type="button" onClick={() => setParamsOpen(false)}>
                完成
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
