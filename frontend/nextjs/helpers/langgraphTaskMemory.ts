import { buildBackendUrl } from './backendUrl';

export interface LanggraphRunIdentity {
  researchId: string;
  sessionId?: string | null;
  parentResearchId?: string | null;
}

export interface TaskMemoryReuseQuery {
  sessionId?: string | null;
  parentResearchId?: string | null;
  excludeResearchId?: string | null;
}

export interface LanggraphGraphInputOptions {
  query: string;
  reportSource: string;
  researchId?: string | null;
  sessionId?: string | null;
  parentResearchId?: string | null;
  reusePayload?: Record<string, unknown> | null;
}

export interface LanggraphSnapshotRequest {
  research_id: string;
  session_id?: string;
  parent_research_id?: string;
  snapshot: Record<string, unknown>;
}

type FetchLike = (
  input: string,
  init?: RequestInit
) => Promise<{ ok: boolean; json: () => Promise<unknown> }>;

const trimmed = (value: unknown): string => (typeof value === 'string' ? value.trim() : '');

export const createLanggraphResearchId = (): string => {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `langgraph-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
};

export const buildTaskMemoryReuseUrl = (
  backendHost: string,
  query: TaskMemoryReuseQuery
): string => {
  const params = new URLSearchParams();
  const sessionId = trimmed(query.sessionId);
  const parentResearchId = trimmed(query.parentResearchId);
  const excludeResearchId = trimmed(query.excludeResearchId);
  if (sessionId) params.set('session_id', sessionId);
  if (parentResearchId) params.set('parent_research_id', parentResearchId);
  if (excludeResearchId) params.set('exclude_research_id', excludeResearchId);
  const search = params.toString();
  const base = buildBackendUrl(backendHost, '/api/task-memory/reuse');
  return search ? `${base}?${search}` : base;
};

export const extractReusePayload = (data: unknown): Record<string, unknown> | null => {
  if (!data || typeof data !== 'object' || Array.isArray(data)) return null;
  const reuse = (data as { reuse?: unknown }).reuse;
  if (!reuse || typeof reuse !== 'object' || Array.isArray(reuse)) return null;
  return reuse as Record<string, unknown>;
};

export const fetchLanggraphReusePayload = async (
  backendHost: string,
  query: TaskMemoryReuseQuery,
  fetchImpl: FetchLike = fetch
): Promise<Record<string, unknown> | null> => {
  const host = trimmed(backendHost);
  if (!host) return null;
  try {
    const response = await fetchImpl(buildTaskMemoryReuseUrl(host, query), { cache: 'no-store' });
    if (!response || !response.ok) return null;
    return extractReusePayload(await response.json());
  } catch {
    return null;
  }
};

export const buildLanggraphGraphInput = (
  baseTask: Record<string, unknown>,
  options: LanggraphGraphInputOptions
): Record<string, unknown> => {
  const base = baseTask && typeof baseTask === 'object' ? baseTask : {};
  const rawTask =
    base.task && typeof base.task === 'object' && !Array.isArray(base.task)
      ? (base.task as Record<string, unknown>)
      : {};
  const taskFields: Record<string, unknown> = {
    ...rawTask,
    query: options.query,
    source: options.reportSource,
  };
  const researchId = trimmed(options.researchId);
  const sessionId = trimmed(options.sessionId);
  const parentResearchId = trimmed(options.parentResearchId);
  if (researchId) taskFields.research_id = researchId;
  if (sessionId) taskFields.session_id = sessionId;
  if (parentResearchId) taskFields.parent_research_id = parentResearchId;
  if (
    options.reusePayload &&
    typeof options.reusePayload === 'object' &&
    !Array.isArray(options.reusePayload)
  ) {
    taskFields.session_reuse = options.reusePayload;
  }
  // 只发送图所需的 task 字段；配置里的示例占位字段（如字符串 research_data）会触发状态合并类型错误。
  return { task: taskFields };
};

export const buildLanggraphSnapshotRequest = (
  identity: LanggraphRunIdentity,
  snapshot: unknown
): LanggraphSnapshotRequest | null => {
  const researchId = trimmed(identity?.researchId);
  if (!researchId) return null;
  if (!snapshot || typeof snapshot !== 'object' || Array.isArray(snapshot)) return null;
  const sessionId = trimmed(identity.sessionId) || researchId;
  const parentResearchId = trimmed(identity.parentResearchId);
  return {
    research_id: researchId,
    session_id: sessionId,
    ...(parentResearchId ? { parent_research_id: parentResearchId } : {}),
    snapshot: snapshot as Record<string, unknown>,
  };
};

export const submitLanggraphSnapshot = async (
  backendHost: string,
  identity: LanggraphRunIdentity,
  snapshot: unknown,
  fetchImpl: FetchLike = fetch
): Promise<boolean> => {
  const host = trimmed(backendHost);
  const body = buildLanggraphSnapshotRequest(identity, snapshot);
  if (!host || !body) return false;
  try {
    const response = await fetchImpl(buildBackendUrl(host, '/api/task-memory/snapshot'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!response || !response.ok) return false;
    const data = await response.json();
    if (data && typeof data === 'object') {
      const record = data as { saved?: unknown; success?: unknown };
      if (record.saved === false || record.success === false) return false;
    }
    return true;
  } catch {
    return false;
  }
};
