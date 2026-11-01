"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import type { ChatBoxSettings, ChatMessage, Data } from "@/types/data";
import type { ResearchStatus } from "@/hooks/researchState";
import { preprocessOrderedData } from "@/utils/dataProcessing";
import { markdownToHtml } from "@/helpers/markdownHelper";
import { resolveBackendHost } from "@/helpers/backendUrl";
import { REPORT_TYPE_LABELS } from "@/config/researchOptions";

interface DesktopReportProps {
  question: string;
  answer: string;
  orderedData: Data[];
  allLogs: { header?: string; text?: string; metadata?: unknown }[];
  chatMessages?: ChatMessage[];
  chatBoxSettings: ChatBoxSettings;
  loading: boolean;
  status?: ResearchStatus;
  reportType?: string;
  isProcessingChat?: boolean;
  onBack: () => void;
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

const DownloadIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
    <path d="M12 3v12m0 0 4-4m-4 4-4-4" />
    <path d="M5 21h14" />
  </svg>
);

const BackIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
    <path d="M15 19l-7-7 7-7" />
  </svg>
);

const SparkIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
    <path d="m12 3 1.6 5.4L19 10l-5.4 1.6L12 17l-1.6-5.4L5 10l5.4-1.6L12 3Z" />
  </svg>
);

const SendIcon = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
    <path d="M7 17 17 7M9 7h8v8" />
  </svg>
);

const formatHost = (path: string): string | null => {
  const resolution = resolveBackendHost();
  if (resolution.error) return null;
  return `${resolution.host}/${path.replace(/^\/+/, "")}`;
};

export default function DesktopReport({
  question,
  answer,
  orderedData,
  allLogs,
  chatMessages = [],
  chatBoxSettings,
  loading,
  status = "ready",
  reportType = "",
  isProcessingChat = false,
  onBack,
  onStop,
  handleChat,
}: DesktopReportProps) {
  const [tab, setTab] = useState<TabKey>("report");
  const [reportHtml, setReportHtml] = useState("");
  const [chatInput, setChatInput] = useState("");
  const chatComposingRef = useRef(false);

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
        return { key, label, href: value ? formatHost(value) : null, exists: Boolean(value) };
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

  const statusMessage = STATUS_MESSAGES[status];
  const chatUnavailableReason = loading
    ? "报告完成后可以继续追问。"
    : status === "failed" || status === "disconnected"
      ? "本次研究未完成，暂不可追问。"
      : status === "stopped"
        ? "已停止接收，未完成的报告暂不可追问。"
        : "";
  const chatDisabled = Boolean(chatUnavailableReason);
  const showCopilot = chatBoxSettings.layoutType === "copilot" && Boolean(handleChat);
  const markdownTitle = useMemo(() => {
    const match = reportText.match(/^\s*#\s+(.+?)\s*(?:\r?\n|$)/);
    return match ? match[1].trim() : "";
  }, [reportText]);
  const displayTitle = markdownTitle || question || "研究报告";
  const hideFirstHeading = Boolean(markdownTitle) && /^\s*<h1[\s>]/i.test(reportHtml);

  const chatPanel = (
    <aside className="wd-copilot" aria-label="报告追问">
      <div className="wd-copilot-head">
        <div>
          <h2>继续往深处问。</h2>
          <p className="wd-copilot-desc">从报告出发，比较观点、展开细节，或者换个角度思考。</p>
        </div>
        <SparkIcon />
      </div>

      {!chatDisabled && (
        <div className="wd-copilot-prompts">
          {CHAT_SUGGESTIONS.map((suggestion) => (
            <button
              key={suggestion}
              className="wd-copilot-prompt"
              type="button"
              onClick={() => setChatInput(suggestion)}
            >
              {suggestion}
              <SendIcon />
            </button>
          ))}
        </div>
      )}

      <div className="wd-chat-messages">
        {chatDisabled ? (
          <div className="wd-chat-empty">{chatUnavailableReason}</div>
        ) : chatMessages.length === 0 ? (
          <div className="wd-chat-empty">还没有追问记录。问一个关于这份报告的问题，回答会与报告一起保存。</div>
        ) : (
          chatMessages.map((message, index) => {
            const toolCalls = Array.isArray(message.metadata?.tool_calls)
              ? message.metadata.tool_calls
              : [];
            return (
              <div
                key={`${message.timestamp || index}-${message.role}`}
                className="wd-chat-message"
                data-role={message.role}
              >
                {message.content}
                {toolCalls.length > 0 && (
                  <div className="wd-chat-tools">
                    {toolCalls.map((call: any, callIndex: number) => {
                      const sources = Array.isArray(call?.search_metadata?.sources)
                        ? call.search_metadata.sources
                        : [];
                      return (
                        <div key={`${call?.tool || "tool"}-${callIndex}`}>
                          <span>{call?.tool || "工具"}{call?.query ? ` · ${call.query}` : ""}</span>
                          {sources.slice(0, 3).map((source: any, sourceIndex: number) => (
                            <a
                              key={`${source?.url || "source"}-${sourceIndex}`}
                              href={source?.url}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              {source?.title || source?.url}
                            </a>
                          ))}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      <form
        className="wd-chat-input"
        onSubmit={(event) => {
          event.preventDefault();
          const message = chatInput.trim();
          if (!message || isProcessingChat || !handleChat) return;
          handleChat(message);
          setChatInput("");
        }}
      >
        <textarea
          value={chatInput}
          onChange={(event) => setChatInput(event.target.value)}
          onCompositionStart={() => {
            chatComposingRef.current = true;
          }}
          onCompositionEnd={() => {
            chatComposingRef.current = false;
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !chatComposingRef.current) {
              event.preventDefault();
              const message = chatInput.trim();
              if (!message || isProcessingChat || !handleChat) return;
              handleChat(message);
              setChatInput("");
            }
          }}
          placeholder={chatDisabled ? chatUnavailableReason : "针对这份报告继续提问…"}
          rows={3}
          aria-label="追问内容"
          disabled={chatDisabled}
        />
        <div className="wd-chat-actions">
          <button className="wd-chat-send" type="submit" disabled={chatDisabled || isProcessingChat || !chatInput.trim()}>
            {isProcessingChat ? "思考中…" : "发送"}
            <SendIcon />
          </button>
        </div>
      </form>
      <p className="wd-copilot-note">{chatDisabled ? "未完成的报告不会进入追问。" : "追问会使用当前完整报告与上下文，失败不会替换报告。"}</p>
    </aside>
  );

  return (
    <div className="wd-report" data-copilot={showCopilot}>
      <div className="wd-report-main">
        <button className="wd-back" type="button" onClick={onBack}>
          <BackIcon />
          返回工作台
        </button>

        <h1 className="wd-report-title">{displayTitle}</h1>
        <div className="wd-report-meta">
          <span>{reportType ? REPORT_TYPE_LABELS[reportType] || reportType : "类型未记录"}</span>
          <span className="wd-dot">·</span>
          <span>{sources.length} 份参考资料</span>
          <span className="wd-dot">·</span>
          <span>{processItems.length} 条过程记录</span>
          {loading && (
            <>
              <span className="wd-dot">·</span>
              <span>研究进行中</span>
            </>
          )}
        </div>

        {statusMessage && <div className="wd-status-banner">{statusMessage}</div>}

        <div
          className="wd-tabs"
          role="tablist"
          aria-label="报告内容"
          onKeyDown={(event) => {
            const order: TabKey[] = ["report", "sources", "process"];
            if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)) return;
            event.preventDefault();
            const currentIndex = order.indexOf(tab);
            let nextIndex = currentIndex;
            if (event.key === "ArrowRight") nextIndex = (currentIndex + 1) % order.length;
            if (event.key === "ArrowLeft") nextIndex = (currentIndex - 1 + order.length) % order.length;
            if (event.key === "Home") nextIndex = 0;
            if (event.key === "End") nextIndex = order.length - 1;
            const nextTab = order[nextIndex];
            setTab(nextTab);
            window.requestAnimationFrame(() => {
              document.querySelector<HTMLButtonElement>(`[data-tab="${nextTab}"]`)?.focus();
            });
          }}
        >
          <button
            className="wd-tab"
            role="tab"
            data-tab="report"
            aria-selected={tab === "report"}
            data-active={tab === "report"}
            type="button"
            onClick={() => setTab("report")}
          >
            研究报告
          </button>
          <button
            className="wd-tab"
            role="tab"
            data-tab="sources"
            aria-selected={tab === "sources"}
            data-active={tab === "sources"}
            type="button"
            onClick={() => setTab("sources")}
          >
            参考资料 {sources.length > 0 ? sources.length : ""}
          </button>
          <button
            className="wd-tab"
            role="tab"
            data-tab="process"
            aria-selected={tab === "process"}
            data-active={tab === "process"}
            type="button"
            onClick={() => setTab("process")}
          >
            研究过程
          </button>
        </div>

        {tab === "report" && (
          <>
            {reportHtml ? (
              <div
                className="wd-prose"
                data-hide-first-heading={hideFirstHeading ? "true" : "false"}
                dangerouslySetInnerHTML={{ __html: reportHtml }}
              />
            ) : (
              <div className="wd-empty">
                {loading ? "正在等待报告内容。研究事件到达后会显示在这里。" : "这次任务还没有可显示的报告正文。"}
              </div>
            )}
            {loading && onStop && (
              <button className="wd-pill" data-tone="danger" type="button" onClick={onStop} style={{ marginTop: 20 }}>
                停止接收
              </button>
            )}
            {downloadFormats.length > 0 ? (
              <div className="wd-downloads">
                {downloadFormats.map((item) =>
                  item.href ? (
                    <a key={item.key} className="wd-download" href={item.href} target="_blank" rel="noopener noreferrer">
                      <DownloadIcon />
                      导出 {item.label}
                    </a>
                  ) : (
                    <span key={item.key} className="wd-download" aria-disabled="true">
                      <DownloadIcon />
                      {item.label} {item.exists ? "地址不可用" : "未生成"}
                    </span>
                  )
                )}
              </div>
            ) : (
              <div className="wd-downloads">
                <span className="wd-download" aria-disabled="true">
                  <DownloadIcon />
                  {loading ? "导出将在研究完成后生成" : "本次任务没有返回导出文件"}
                </span>
              </div>
            )}
          </>
        )}

        {tab === "sources" &&
          (sources.length === 0 ? (
            <div className="wd-empty">这次任务没有收到可展示的来源。报告正文仍可阅读。</div>
          ) : (
            <div className="wd-source-list">
              {sources.map((source, index) => (
                <div className="wd-source-item" key={`${source.url || "source"}-${index}`}>
                  <span className="wd-source-index">{index + 1}</span>
                  <div className="wd-source-body">
                    <a href={source.url} target="_blank" rel="noopener noreferrer">
                      {source.name || source.url || "未命名来源"}
                    </a>
                    <span>{source.url || "无 URL"}</span>
                  </div>
                </div>
              ))}
            </div>
          ))}

        {tab === "process" &&
          (processItems.length === 0 ? (
            <div className="wd-empty">这次任务没有可展示的过程日志。</div>
          ) : (
            <div className="wd-log-list">
              {processItems.map((log, index) => (
                <div className="wd-log-item" key={`${log.header || "log"}-${index}`}>
                  {log.header && <strong>{log.header}</strong>}
                  {log.text || "（无内容）"}
                </div>
              ))}
            </div>
          ))}

        {!showCopilot && handleChat && (
          <div style={{ marginTop: 36 }}>
            {chatPanel}
          </div>
        )}
      </div>

      {showCopilot && chatPanel}
    </div>
  );
}
