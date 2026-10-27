import React from "react";
import { useDropzone } from 'react-dropzone';
import { useDocumentLibrary } from "@/hooks/useDocumentLibrary";

const STATUS_LABELS: Record<string, string> = {
  pending: "排队中",
  uploading: "上传并解析中",
  success: "已上传",
  error: "失败",
  skipped: "已跳过",
};

const FileUpload = () => {
  const { files, loading, busy, error, uploads, uploadFiles, deleteFile } = useDocumentLibrary();

  const { getRootProps, getInputProps } = useDropzone({
    onDrop: (acceptedFiles: File[]) => {
      uploadFiles(acceptedFiles);
    },
  });

  return (
    <div className={"mb-4 w-full"}>
      {error && <p className="mb-2 text-sm text-red-400">{error}</p>}
      <div {...getRootProps()} style={{ border: '2px dashed #cccccc', padding: '20px', textAlign: 'center' }}>
        <input {...getInputProps()} />
        <p>{busy ? 'Uploading…' : "Drag 'n' drop some files here, or click to select files"}</p>
        <p className="mt-1 text-xs text-gray-400">每个文件单独上传；同名文件会先确认覆盖。</p>
      </div>

      <h2 className={"text-gray-900 mt-2 text-xl"}>Uploaded Files</h2>
      {loading ? (
        <p className="text-sm text-gray-400">Loading document list…</p>
      ) : files.length === 0 ? (
        <p className="text-sm text-gray-400">文档库为空。本地/混合研究前请先上传文档。</p>
      ) : (
        <ul role={"list"} className={"my-2 divide-y divide-gray-100"}>
          {files.map(file => (
            <li key={file} className={"flex justify-between gap-x-6 py-1"}>
              <span className={"flex-1"}>{file}</span>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  if (window.confirm(`删除文档「${file}」？`)) {
                    deleteFile(file);
                  }
                }}
              >
                <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth="1.5"
                    stroke="currentColor" className="size-6">
                  <path strokeLinecap="round" strokeLinejoin="round"
                        d="m14.74 9-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 0 1-2.244 2.077H8.084a2.25 2.25 0 0 1-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 0 0-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 0 1 3.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 0 0-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 0 0-7.5 0"/>
                </svg>
              </button>
            </li>
          ))}
        </ul>
      )}

      {uploads.length > 0 && (
        <ul className="my-2 space-y-1 text-sm">
          {uploads.map(item => (
            <li
              key={item.name}
              className={
                item.status === 'success'
                  ? 'text-emerald-500'
                  : item.status === 'error'
                    ? 'text-red-400'
                    : 'text-gray-400'
              }
            >
              {item.name}：{STATUS_LABELS[item.status] || item.status}
              {item.message && item.status !== 'success' ? `（${item.message}）` : ''}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};

export default FileUpload;
