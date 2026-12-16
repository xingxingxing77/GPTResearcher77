import type { ResearchHistoryItem, ResearchSessionContext } from "../types/data";

export const PENDING_CONTINUE_KEY = "gptr.pendingContinueResearch";

export interface PendingContinueRequest {
  question: string;
  sessionId: string;
  parentResearchId: string;
}

type ContinueStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

const defaultStorage = (): ContinueStorage | null => {
  try {
    return typeof window !== "undefined" ? window.sessionStorage : null;
  } catch {
    return null;
  }
};

export const resolveReportSessionId = (
  report: Pick<ResearchHistoryItem, "id" | "session_id"> | null | undefined
): string => {
  if (!report) return "";
  const stored = typeof report.session_id === "string" ? report.session_id.trim() : "";
  return stored || report.id || "";
};

export const resolveRunSessionContext = (
  researchId: string,
  context?: ResearchSessionContext | null
): { sessionId: string; parentResearchId: string | null } => {
  const inherited = typeof context?.sessionId === "string" ? context.sessionId.trim() : "";
  const parent = typeof context?.parentResearchId === "string" ? context.parentResearchId.trim() : "";
  return {
    sessionId: inherited || researchId,
    parentResearchId: parent || null,
  };
};

export const buildContinueRequest = (
  report: Pick<ResearchHistoryItem, "id" | "session_id">,
  question: string
): PendingContinueRequest | null => {
  const trimmed = typeof question === "string" ? question.trim() : "";
  const sessionId = resolveReportSessionId(report);
  const parentResearchId = typeof report.id === "string" ? report.id.trim() : "";
  if (!trimmed || !sessionId || !parentResearchId) return null;
  return { question: trimmed, sessionId, parentResearchId };
};

export const stageContinueRequest = (
  request: PendingContinueRequest,
  storage: ContinueStorage | null = defaultStorage()
): boolean => {
  if (!storage) return false;
  try {
    storage.setItem(PENDING_CONTINUE_KEY, JSON.stringify(request));
    return true;
  } catch {
    return false;
  }
};

export const consumePendingContinueRequest = (
  storage: ContinueStorage | null = defaultStorage()
): PendingContinueRequest | null => {
  if (!storage) return null;
  try {
    const raw = storage.getItem(PENDING_CONTINUE_KEY);
    if (!raw) return null;
    storage.removeItem(PENDING_CONTINUE_KEY);
    const parsed = JSON.parse(raw);
    if (
      !parsed ||
      typeof parsed.question !== "string" ||
      typeof parsed.sessionId !== "string" ||
      typeof parsed.parentResearchId !== "string"
    ) {
      return null;
    }
    const question = parsed.question.trim();
    const sessionId = parsed.sessionId.trim();
    const parentResearchId = parsed.parentResearchId.trim();
    if (!question || !sessionId || !parentResearchId) return null;
    return { question, sessionId, parentResearchId };
  } catch {
    try {
      storage.removeItem(PENDING_CONTINUE_KEY);
    } catch {
      // ignore storage failures
    }
    return null;
  }
};
