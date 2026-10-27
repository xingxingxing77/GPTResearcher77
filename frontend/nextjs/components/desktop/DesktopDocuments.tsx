"use client";

import React, { useRef } from "react";
import { useDocumentLibrary } from "@/hooks/useDocumentLibrary";

const STATUS_LABELS: Record<string, string> = {
  pending: "排队中",
  uploading: "上传并解析中",
  success: "已上传",
  error: "失败",
  skipped: "已跳过",
};

export default function DesktopDocuments() {
  const { files, loading, busy, error, uploads, uploadFiles, deleteFile } = useDocumentLibrary();
  const inputRef = useRef<HTMLInputElement>(null);

  return (
    <section className="wd-docs" aria-label="文档库">
      <div className="wd-docs-head">
        <div>
          <h3>文档库</h3>
          <p>本地与混合研究使用服务端文档库。每个文件单独上传、单独显示解析结果。</p>
        </div>
        <div className="wd-docs-actions">
          <span>{files.length} 份文档</span>
          <button
            className="wd-docs-upload"
            type="button"
            disabled={busy}
            onClick={() => inputRef.current?.click()}
          >
            {busy ? "上传中…" : "上传文档"}
          </button>
        </div>
      </div>

      <input
        ref={inputRef}
        type="file"
        multiple
        hidden
        onChange={(event) => {
          if (event.target.files && event.target.files.length > 0) {
            uploadFiles(event.target.files);
          }
          event.target.value = "";
        }}
      />

      {error && <p className="wd-docs-error">{error}</p>}

      {loading ? (
        <p className="wd-docs-empty">正在读取文档库…</p>
      ) : files.length === 0 ? (
        <p className="wd-docs-empty">
          文档库为空。请先上传至少一份文档；空库时本地与混合研究无法开始。
        </p>
      ) : (
        <ul className="wd-docs-list">
          {files.map((file) => (
            <li key={file}>
              <span title={file}>{file}</span>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  if (window.confirm(`删除文档「${file}」？这不会影响已有报告。`)) {
                    deleteFile(file);
                  }
                }}
              >
                删除
              </button>
            </li>
          ))}
        </ul>
      )}

      {uploads.length > 0 && (
        <ul className="wd-docs-status" aria-live="polite">
          {uploads.map((item) => (
            <li key={item.name} data-status={item.status}>
              <span>{item.name}</span>
              <span>
                {STATUS_LABELS[item.status] || item.status}
                {item.message && item.status !== "success" ? `：${item.message}` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}

      <p className="wd-docs-note">支持 PDF、DOCX、TXT、Markdown 等可提取文本的文件；扫描件需要先完成 OCR。</p>
    </section>
  );
}
