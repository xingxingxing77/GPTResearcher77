"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import type { ChatMessage, Data } from "@/types/data";
import type { ResearchStatus } from "@/hooks/researchState";
import { preprocessOrderedData } from "@/utils/dataProcessing";
import { markdownToHtml } from "@/helpers/markdownHelper";
import { resolveBackendHost } from "@/helpers/backendUrl";
import { REPORT_TYPE_LABELS } from "@/config/researchOptions";
import "./mobile-domain.css";

interface MobileReportProps {
  question: string;
  answer: string;
  orderedData: Data[];
  allLogs: { header?: string; text?: string; metadata?: unknown }[];
  chatMessages?: ChatMessage[];
  loading: boolean;
  status?: ResearchStatus;
  reportType?: string;
  isProcessingChat?: boolean;
  onStop?: () => void;
  handleChat?: (message: string) => void;
}

type TabKey = "report" | "sources" | "process";

const CHAT_SUGGESTIONS = [
  "这份报告最关键的结论是什么？",
  "有哪些证据还不足以支撑结论？",
  "如果继续研究，下一步该查什么？",
];

const STATUS_MESSAGES: Partial<Record<ResearchStatus, string>> = {
  failed: "研究过程中出现错误，已保留当前可读内容。",
  disconnected: "连接已断开，研究未完成。当前内容已保留。",
  stopped: "已停止接收。当前内容已保留，服务器端是否继续运行未确认。",
};

const buildHref = (path: string): string | null => {
  const resolution = resolveBackendHost();
  if (resolution.error) return null;
  return `${resolution.host}/${path.replace(/^\/+/, "")}`;
};

const SendIcon = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
    <path d="M4 12h15M13 6l6 6-6 6" />
  </svg>
);

export default function MobileReport({
  question,
  answer,
  orderedData,
  allLogs,
  chatMessages = [],
  loading,
  status,
  reportType,
  isProcessingChat = false,
  onStop,
  handleChat,
}: MobileReportProps) {
  const [tab, setTab] = useState<TabKey>("report");
  const [draft, setDraft] = useState("");
  const [reportHtml, setReportHtml] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);

  const groupedData = useMemo(() => preprocessOrderedData(orderedData), [orderedData]);

  const reportText = useMemo(() => {
    if (answer && answer.trim()) return answer;
    const blocks = groupedData.filter((item: any) => item.type === "reportBlock");
    return blocks.length > 0 ? blocks[blocks.length - 1].content || "" : "";
  }, [answer, groupedData]);

  const sources = useMemo(
    () =>
      groupedData.flatMap((item: any) =>
        item.type === "sourceBlock" && Array.isArray(item.items) ? item.items : []
      ) as { name?: string; url?: string }[],
    [groupedData]
  );

  const processItems = useMemo(() => {
    if (allLogs.length > 0) return allLogs;
    return orderedData
      .filter((item) => (item as any).type === "logs" || (item as any).type === "error")
      .map((item) => {
        const raw = item as any;
        const text = typeof raw.output === "string"
          ? raw.output
          : raw.metadata
            ? String(raw.metadata)
            : "";
        return { header: raw.content || raw.type, text };
      });
  }, [allLogs, orderedData]);

  const downloadFormats = useMemo(() => {
    const pathData = groupedData.find((item: any) => item.type === "path")?.output as
      | Record<string, string>
      | undefined;
    if (!pathData || typeof pathData !== "object") return [];
    const labels: Array<[string, string]> = [
      ["pdf", "PDF"],
      ["docx", "DOCX"],
      ["md", "Markdown"],
      ["json", "JSON"],
    ];
    return labels
      .filter(([key]) => key !== "json" || Object.prototype.hasOwnProperty.call(pathData, key))
      .map(([key, label]) => {
        const value = typeof pathData[key] === "string" ? pathData[key].trim() : "";
        return { key, label, href: value ? buildHref(value) : null, exists: Boolean(value) };
      });
  }, [groupedData]);

  useEffect(() => {
    let cancelled = false;
    if (!reportText) {
      setReportHtml("");
      return;
    }
    markdownToHtml(reportText).then((html) => {
      if (!cancelled) setReportHtml(html);
    });
    return () => {
      cancelled = true;
    };
  }, [reportText]);

  useEffect(() => {
    setTab("report");
  }, [question]);

  const markdownTitle = useMemo(() => {
    const match = reportText.match(/^\s*#\s+(.+?)\s*(?:\r?\n|$)/);
    return match ? match[1].trim() : "";
  }, [reportText]);

  const hideFirstHeading = Boolean(markdownTitle) && /^\s*<h1[\s>]/i.test(reportHtml);
  const statusMessage = status ? STATUS_MESSAGES[status] : undefined;
  const tone = loading ? "running" : status === "failed" || status === "disconnected" ? "failed" : status === "stopped" ? "failed" : "done";
  const chatUnavailableReason = loading
    ? "报告完成后可以继续追问。"
    : status === "failed" || status === "disconnected"
      ? "本次研究未完成，暂不可追问。"
      : status === "stopped"
        ? "已停止接收，未完成的报告暂不可追问。"
        : "";
  const chatDisabled = Boolean(chatUnavailableReason) || !handleChat;

  const send = (message: string) => {
    const text = message.trim();
    if (!text || chatDisabled || isProcessingChat) return;
    setDraft("");
    handleChat?.(text);
  };

  const tabs: Array<[TabKey, string]> = [
    ["report", "研究报告"],
    ["sources", `参考资料 ${sources.length}`],
    ["process", `研究过程 ${processItems.length}`],
  ];

  return (
    <div className="wm-fill">
      <div className="wm-scroll" ref={scrollRef}>
        <div className="wm-status">
          <span className="wm-dot" data-tone={tone} />
          <span>
            {loading
              ? "研究进行中…"
              : statusMessage || `${REPORT_TYPE_LABELS[reportType || ""] || "研究报告"} · ${sources.length} 份参考资料 · ${processItems.length} 条过程记录`}
          </span>
        </div>

        {statusMessage && <p className="wm-error">{statusMessage}</p>}

        <div className="wm-tabs" role="tablist" aria-label="报告视图">
          {tabs.map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === "report" && (
          <>
            <p className="wm-meta">{markdownTitle || question || "未命名研究"}</p>
            {reportHtml ? (
              <div
                className="wm-doc"
                data-hide-first-heading={hideFirstHeading ? "1" : undefined}
                dangerouslySetInnerHTML={{ __html: reportHtml }}
              />
            ) : (
              <p className="wm-empty" style={{ margin: "0 16px" }}>
                {loading
                  ? "正在等待报告内容。研究事件到达后会显示在这里。"
                  : "本次任务没有返回报告正文。"}
              </p>
            )}
          </>
        )}

        {tab === "sources" && (
          <div style={{ padding: "0 16px 20px" }}>
            {sources.length === 0 ? (
              <p className="wm-empty">本次研究没有返回来源。</p>
            ) : (
              sources.map((source, index) => (
                <div className="wm-source" key={`${source.url || "source"}-${index}`}>
                  <span className="wm-source-n">{index + 1}</span>
                  <span style={{ minWidth: 0 }}>
                    {source.url ? (
                      <a href={source.url} target="_blank" rel="noopener noreferrer">
                        {source.name || "未命名来源"}
                      </a>
                    ) : (
                      <span>{source.name || "未命名来源"}</span>
                    )}
                    <span className="wm-source-u">{source.url || "无 URL"}</span>
                  </span>
                </div>
              ))
            )}
          </div>
        )}

        {tab === "process" && (
          <div style={{ padding: "0 16px 20px" }}>
            {processItems.length === 0 ? (
              <p className="wm-empty">本次任务没有返回过程记录。</p>
            ) : (
              processItems.map((item, index) => (
                <div className="wm-log" key={`${item.header || "log"}-${index}`}>
                  <span>{item.header || "日志"}</span>
                  <span style={{ minWidth: 0 }}>{item.text || ""}</span>
                </div>
              ))
            )}
          </div>
        )}
      </div>

      <div className="wm-toolbar">
        {downloadFormats.length === 0 ? (
          <span className="wm-chip" aria-disabled="true" title="导出将在研究完成后生成">
            {loading ? "导出将在研究完成后生成" : "本次任务没有返回导出文件"}
          </span>
        ) : (
          downloadFormats.map((item) =>
            item.href ? (
              <a
                key={item.key}
                className="wm-chip"
                href={item.href}
                target="_blank"
                rel="noopener noreferrer"
              >
                导出 {item.label}
              </a>
            ) : (
              <span key={item.key} className="wm-chip" aria-disabled="true">
                导出 {item.label} · {item.exists ? "地址不可用" : "未生成"}
              </span>
            )
          )
        )}
        <span className="wm-spacer" />
        {loading && onStop && (
          <button className="wm-chip" type="button" onClick={onStop}>
            停止接收
          </button>
        )}
      </div>

      {chatDisabled ? (
        <p className="wm-ask-note">{chatUnavailableReason || "未完成的报告不会进入追问。"}</p>
      ) : (
        <>
          {chatMessages.length === 0 && (
            <div className="wm-suggest" style={{ paddingTop: 8 }}>
              <div className="wm-suggest-row">
                {CHAT_SUGGESTIONS.map((suggestion) => (
                  <button key={suggestion} type="button" onClick={() => send(suggestion)}>
                    {suggestion}
                  </button>
                ))}
              </div>
            </div>
          )}
          <form
            className="wm-ask"
            onSubmit={(event) => {
              event.preventDefault();
              send(draft);
            }}
          >
            <textarea
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="接着上次的思考。"
              rows={1}
              aria-label="报告追问"
              enterKeyHint="send"
            />
            <button className="wm-send" type="submit" disabled={!draft.trim() || isProcessingChat} aria-label="发送">
              <SendIcon />
            </button>
          </form>
        </>
      )}
    </div>
  );
}
