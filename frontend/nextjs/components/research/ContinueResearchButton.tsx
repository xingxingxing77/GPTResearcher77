"use client";

import React, { useEffect, useRef, useState } from "react";

interface ContinueResearchButtonProps {
  onContinue: (question: string) => void;
  disabled?: boolean;
  buttonClassName?: string;
  buttonLabel?: string;
}

export default function ContinueResearchButton({
  onContinue,
  disabled = false,
  buttonClassName = "wd-pill",
  buttonLabel = "同会话继续研究",
}: ContinueResearchButtonProps) {
  const [open, setOpen] = useState(false);
  const [question, setQuestion] = useState("");
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    if (!open) return;
    inputRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open]);

  const close = () => {
    setOpen(false);
    setQuestion("");
  };

  const submit = () => {
    const trimmed = question.trim();
    if (!trimmed) return;
    const nextQuestion = trimmed;
    setOpen(false);
    setQuestion("");
    onContinue(nextQuestion);
  };

  return (
    <>
      <button
        className={buttonClassName}
        type="button"
        disabled={disabled}
        onClick={() => setOpen(true)}
      >
        {buttonLabel}
      </button>
      {open && (
        <div
          className="wd-continue-veil"
          role="presentation"
          onClick={(event) => {
            if (event.target === event.currentTarget) close();
          }}
        >
          <div className="wd-continue-dialog" role="dialog" aria-modal="true" aria-label="同会话继续研究">
            <h2>同会话继续研究</h2>
            <p>新研究沿用当前报告的会话编号，并优先使用上一轮已抓到的证据。</p>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                submit();
              }}
            >
              <textarea
                ref={inputRef}
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="基于这份报告，继续研究什么？"
                rows={4}
                aria-label="同会话继续研究问题"
              />
              <div className="wd-continue-actions">
                <button className="wd-pill" type="button" onClick={close}>
                  取消
                </button>
                <button
                  className="wd-pill"
                  data-tone="solid"
                  type="submit"
                  disabled={!question.trim()}
                >
                  开始继续研究
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
}
