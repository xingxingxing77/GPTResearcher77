"use client";

import React, { useState } from "react";
import Modal from "../Settings/Modal";
import type { ChatBoxSettings, ResearchHistoryItem } from "@/types/data";
import "./white-domain.css";

interface DesktopShellProps {
  history: ResearchHistoryItem[];
  active: "home" | "report";
  breadcrumb: string;
  onNewResearch: () => void;
  onGoHome?: () => void;
  onSelectResearch: (id: string) => void;
  onOpenHistory?: () => void;
  chatBoxSettings: ChatBoxSettings;
  setChatBoxSettings: React.Dispatch<React.SetStateAction<ChatBoxSettings>>;
  actions?: React.ReactNode;
  children: React.ReactNode;
  variant?: "home" | "report";
  footer?: React.ReactNode;
}

const WorkbenchIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
    <path d="M3 10.5 12 3l9 7.5" />
    <path d="M5 9.5V21h14V9.5" />
  </svg>
);

const HistoryIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
    <path d="M3 12a9 9 0 1 0 3-6.7" />
    <path d="M3 4v5h5" />
    <path d="M12 7v5l3 2" />
  </svg>
);

const PlusIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
    <path d="M12 5v14M5 12h14" />
  </svg>
);

const DocIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
    <path d="M7 3h7l4 4v14H7z" />
    <path d="M14 3v5h5" />
  </svg>
);

const SettingsIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2.8 2.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-4v-.2a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L4.2 17l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.6-1H2.8v-4H3a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L4.2 7 7 4.2l.1.1A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1-1.6v-.2h4V3a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.8 7l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2v4H21a1.7 1.7 0 0 0-1.6 1Z" />
  </svg>
);

export default function DesktopShell({
  history,
  active,
  breadcrumb,
  onNewResearch,
  onGoHome,
  onSelectResearch,
  onOpenHistory,
  chatBoxSettings,
  setChatBoxSettings,
  actions,
  children,
  variant = "home",
  footer,
}: DesktopShellProps) {
  const [preferencesOpen, setPreferencesOpen] = useState(false);
  const recent = history.slice(0, 5);

  const openHistory = () => {
    if (onOpenHistory) {
      onOpenHistory();
      return;
    }
    document.getElementById("wd-recent")?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <div className="wd-root">
      <aside className="wd-sidebar" aria-label="工作台导航">
        <button className="wd-logo" type="button" onClick={onGoHome || onNewResearch} aria-label="返回工作台">
          <img className="wd-logo-mark" src="/img/gptr-logo.png" alt="" width={40} height={40} />
          <span>
            <span className="wd-brand">GPT Researcher</span>
            <span className="wd-brand-sub">独立思考，有据可循</span>
          </span>
        </button>

        <button className="wd-new" type="button" onClick={onNewResearch}>
          <PlusIcon />
          新建研究
        </button>

        <nav className="wd-nav">
          <button className="wd-nav-item" data-active={active === "home"} type="button" onClick={onGoHome || onNewResearch}>
            <WorkbenchIcon />
            研究工作台
          </button>
          <button className="wd-nav-item" type="button" onClick={openHistory}>
            <HistoryIcon />
            研究记录
            <span className="wd-nav-count">{history.length}</span>
          </button>
        </nav>

        <p className="wd-side-label">最近打开</p>
        <div className="wd-side-list">
          {recent.length === 0 ? (
            <p className="wd-side-empty">尚无研究记录。提交第一个问题后，这里会保留你的研究。</p>
          ) : (
            recent.map((item) => (
              <button
                key={item.id}
                className="wd-side-item"
                type="button"
                onClick={() => onSelectResearch(item.id)}
                title={item.question}
              >
                <DocIcon />
                <span>{item.question || "未命名研究"}</span>
              </button>
            ))
          )}
        </div>

        <div className="wd-side-bottom">
          <button className="wd-side-action" type="button" onClick={() => setPreferencesOpen(true)}>
            <SettingsIcon />
            研究偏好
          </button>
          <p className="wd-side-note">本地运行 · 研究记录与文档保存在你的服务端</p>
        </div>
      </aside>

      <div className="wd-main-wrap">
        <div className="wd-canvas" data-variant={variant}>
          <div className="wd-topbar">
            <div className="wd-crumb">
              个人空间 <span>/ {breadcrumb}</span>
            </div>
            <div className="wd-top-actions">
              {actions}
              <button className="wd-pill" type="button" onClick={() => setPreferencesOpen(true)}>
                设置
              </button>
            </div>
          </div>
          {children}
        </div>
        {footer}
      </div>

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
