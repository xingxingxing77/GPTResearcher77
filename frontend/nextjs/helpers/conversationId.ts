const CONVERSATION_KEY_PREFIX = 'gptr_conversation_id_';

/** 为一份报告对话生成并复用可选的会话编号；没有报告编号时不生成。 */
export function getConversationId(researchId?: string | null): string | undefined {
  const rid = (researchId || '').trim();
  if (!rid) return undefined;
  const key = `${CONVERSATION_KEY_PREFIX}${rid}`;
  try {
    const existing = window.localStorage.getItem(key);
    if (existing && existing.trim()) return existing.trim();
    const generated =
      typeof window.crypto?.randomUUID === 'function'
        ? window.crypto.randomUUID()
        : `conv-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
    window.localStorage.setItem(key, generated);
    return generated;
  } catch {
    return undefined;
  }
}
