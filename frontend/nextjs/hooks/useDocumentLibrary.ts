import { useCallback, useEffect, useState } from "react";
import { buildBackendUrl, resolveBackendHost } from "../helpers/backendUrl";

export type DocumentUploadState = "pending" | "uploading" | "success" | "error" | "skipped";

export interface DocumentUploadStatus {
  name: string;
  status: DocumentUploadState;
  message?: string;
}

const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : "未知错误";

export const useDocumentLibrary = () => {
  const { host, error: hostError } = resolveBackendHost();
  const [files, setFiles] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [uploads, setUploads] = useState<DocumentUploadStatus[]>([]);

  const refresh = useCallback(async () => {
    if (hostError) {
      setError(hostError);
      setFiles([]);
      setLoading(false);
      return;
    }

    setLoading(true);
    try {
      const response = await fetch(buildBackendUrl(host, "/files/"), { cache: "no-store" });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || data.message || `读取文档列表失败（HTTP ${response.status}）`);
      }
      setFiles(Array.isArray(data.files) ? data.files : []);
      setError("");
    } catch (fetchError) {
      setError(`无法读取文档库：${errorMessage(fetchError)}`);
    } finally {
      setLoading(false);
    }
  }, [host, hostError]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const updateUpload = useCallback((name: string, patch: Partial<DocumentUploadStatus>) => {
    setUploads((previous) =>
      previous.map((item) => (item.name === name ? { ...item, ...patch } : item))
    );
  }, []);

  const uploadFiles = useCallback(async (
    selected: FileList | File[],
    confirmOverwrite?: (name: string) => boolean
  ) => {
    const list = Array.from(selected);
    if (list.length === 0) return;
    if (hostError) {
      setError(hostError);
      return;
    }

    setBusy(true);
    setUploads(list.map((file) => ({ name: file.name, status: "pending" as const })));
    const knownNames = new Set(files);

    for (const file of list) {
      if (knownNames.has(file.name)) {
        const accepted = confirmOverwrite
          ? confirmOverwrite(file.name)
          : window.confirm(`文档库中已存在「${file.name}」。继续上传会覆盖它，是否继续？`);
        if (!accepted) {
          updateUpload(file.name, { status: "skipped", message: "已保留原文件" });
          continue;
        }
      }

      updateUpload(file.name, { status: "uploading" });
      try {
        const formData = new FormData();
        formData.append("file", file);
        const response = await fetch(buildBackendUrl(host, "/upload/"), {
          method: "POST",
          body: formData,
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
          throw new Error(data.detail || data.message || `上传失败（HTTP ${response.status}）`);
        }
        knownNames.add(file.name);
        if (data.parsed === false) {
          updateUpload(file.name, {
            status: "error",
            message: data.message || "文件已保存，但未能解析出文本",
          });
        } else {
          updateUpload(file.name, { status: "success", message: data.filename || file.name });
        }
        await refresh();
      } catch (uploadError) {
        updateUpload(file.name, {
          status: "error",
          message: `上传或解析失败：${errorMessage(uploadError)}`,
        });
      }
    }

    setBusy(false);
  }, [files, host, hostError, refresh, updateUpload]);

  const deleteFile = useCallback(async (name: string) => {
    if (hostError) {
      setError(hostError);
      return false;
    }
    try {
      const response = await fetch(buildBackendUrl(host, `/files/${encodeURIComponent(name)}`), {
        method: "DELETE",
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || data.message || `删除失败（HTTP ${response.status}）`);
      }
      setFiles((previous) => previous.filter((item) => item !== name));
      setUploads((previous) => previous.filter((item) => item.name !== name));
      setError("");
      return true;
    } catch (deleteError) {
      setError(`删除文档失败：${errorMessage(deleteError)}`);
      return false;
    }
  }, [host, hostError]);

  return {
    files,
    loading,
    busy,
    error,
    uploads,
    refresh,
    uploadFiles,
    deleteFile,
  };
};
