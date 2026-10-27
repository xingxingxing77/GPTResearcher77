"use client";

import React, { useMemo, useState } from "react";
import Modal from "../Settings/Modal";
import { REPORT_TYPE_LABELS } from "@/config/researchOptions";
import type { ChatBoxSettings, ResearchHistoryItem } from "@/types/data";
import "../desktop/white-domain.css";
import "./mobile-domain.css";

interface MobileShellProps {
  history: ResearchHistoryItem[];
  active: "home" | "report";
  breadcrumb: string;
  title: string;
  onNewResearch: () => void;
  onGoHome?: () => void;
  onSelectResearch: (id: string) => void;
  onDeleteResearch?: (id: string) => void;
  chatBoxSettings: ChatBoxSettings;
  setChatBoxSettings: React.Dispatch<React.SetStateAction<ChatBoxSettings>>;
  actions?: React.ReactNode;
  children: React.ReactNode;
  /** 报告页需要自己控制滚动（导出条与追问栏固定），其余页面由外壳滚动 */
  scroll?: boolean;
}

const MenuIcon = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
    <path d="M3 6h18M3 12h18M3 18h18" />
  </svg>
);

const BackIcon = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true">
    <path d="M15 18l-6-6 6-6" />
  </svg>
);

const CloseIcon = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true">
    <path d="M18 6 6 18M6 6l12 12" />
  </svg>
);

const WorkbenchIcon = () => (
  <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
    <path d="M3 10.5 12 3l9 7.5" />
    <path d="M5 9.5V21h14V9.5" />
  </svg>
);

const HistoryIcon = () => (
  <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
    <path d="M3 12a9 9 0 1 0 3-6.7" />
    <path d="M3 4v5h5" />
    <path d="M12 7v5l3 2" />
  </svg>
);

const SettingsIcon = () => (
  <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2.8 2.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-4v-.2a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L4.2 17l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.6-1H2.8v-4H3a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L4.2 7 7 4.2l.1.1A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1-1.6v-.2h4V3a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.8 7l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2v4H21a1.7 1.7 0 0 0-1.6 1Z" />
  </svg>
);

const TrashIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
    <path d="M4 7h16M10 11v6M14 11v6" />
    <path d="M6 7l1 13h10l1-13M9 7V4h6v3" />
  </svg>
);

const formatDay = (timestamp?: number | string) => {
  if (!timestamp) return "时间未记录";
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return "时间未记录";
  return `${date.getMonth() + 1}月${date.getDate()}日`;
};

export default function MobileShell({
  history,
  active,
  breadcrumb,
  title,
  onNewResearch,
  onGoHome,
  onSelectResearch,
  onDeleteResearch,
  chatBoxSettings,
  setChatBoxSettings,
  actions,
  children,
  scroll = true,
}: MobileShellProps) {
  const [historyOpen, setHistoryOpen] = useState(false);
  const [preferencesOpen, setPreferencesOpen] = useState(false);
  const [query, setQuery] = useState("");

  const visibleHistory = useMemo(() => {
    const keyword = query.trim().toLowerCase();
    const sorted = [...history].sort((a, b) => Number(b.timestamp || 0) - Number(a.timestamp || 0));
    if (!keyword) return sorted;
    return sorted.filter((item) => (item.question || "").toLowerCase().includes(keyword));
  }, [history, query]);

  return (
    <div className="wm-root">
      <header className="wm-statusbar">
        <span>白域研究台</span>
        <span>{breadcrumb}</span>
      </header>

      <div className="wm-appbar">
        {active === "report" ? (
          <button className="wm-icon" type="button" onClick={onGoHome || onNewResearch} aria-label="返回工作台">
            <BackIcon />
          </button>
        ) : (
          <button className="wm-icon" type="button" onClick={() => setHistoryOpen(true)} aria-label="研究记录">
            <MenuIcon />
          </button>
        )}
        <div className="wm-spacer" style={{ minWidth: 0 }}>
          <h1 className="wm-title">{title}</h1>
          <span className="wm-sub">个人空间 / {breadcrumb}</span>
        </div>
        {actions}
      </div>

      <main className="wm-body" data-noscroll={scroll ? undefined : "1"}>{children}</main>

      <nav className="wm-tabbar" aria-label="工作台导航">
        <button type="button" aria-current={active === "home"} onClick={onGoHome || onNewResearch}>
          <WorkbenchIcon />
          工作台
        </button>
        <button type="button" aria-current={false} onClick={() => setHistoryOpen(true)}>
          <HistoryIcon />
          研究记录 {history.length > 0 ? `(${history.length})` : ""}
        </button>
        <button type="button" aria-current={false} onClick={() => setPreferencesOpen(true)}>
          <SettingsIcon />
          偏好
        </button>
      </nav>

      {historyOpen && (
        <div className="wm-veil" onClick={() => setHistoryOpen(false)}>
          <div className="wm-sheet" onClick={(event) => event.stopPropagation()} role="dialog" aria-label="研究记录">
            <div className="wm-sheet-head">
              <h2>研究记录</h2>
              <span className="wm-spacer" />
              <button className="wm-icon" type="button" onClick={() => setHistoryOpen(false)} aria-label="关闭">
                <CloseIcon />
              </button>
            </div>
            <div className="wm-sheet-body">
              <input
                className="wm-search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="搜索研究记录"
                aria-label="搜索研究记录"
              />
              {visibleHistory.length === 0 ? (
                <p className="wm-empty">
                  {query.trim() ? "没有匹配的研究记录。" : "尚无研究记录。提交第一个问题后，这里会保留你的研究。"}
                </p>
              ) : (
                visibleHistory.map((item) => (
                  <div key={item.id} className="wm-row-actions">
                    <button
                      className="wm-card"
                      type="button"
                      onClick={() => {
                        setHistoryOpen(false);
                        onSelectResearch(item.id);
                      }}
                    >
                      <p className="wm-card-t">{item.question || "未命名研究"}</p>
                      <p className="wm-card-m">
                        {REPORT_TYPE_LABELS[item.report_type || ""] || "类型未记录"} · {formatDay(item.timestamp)}
                      </p>
                    </button>
                    {onDeleteResearch && (
                      <button
                        className="wm-delete"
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
          </div>
        </div>
      )}

      <Modal
        hideTrigger
        controlledOpen={preferencesOpen}
        onOpenChange={setPreferencesOpen}
        chatBoxSettings={chatBoxSettings}
        setChatBoxSettings={setChatBoxSettings}
      />
    </div>
  );
}
