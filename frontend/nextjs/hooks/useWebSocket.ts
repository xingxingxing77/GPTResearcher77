import { useCallback, useEffect, useRef, useState } from 'react';
import { Data, ChatBoxSettings, ResearchSessionContext } from '../types/data';
import { resolveRunSessionContext } from '../helpers/researchSession';
import { buildWebSocketUrl, resolveBackendHost } from '../helpers/backendUrl';
import {
  ResearchEffect,
  ResearchState,
  ResearchStatus,
  createConnectingState,
  markConnected,
  markConnectionClosed,
  markStopped,
  markTransportError,
  reduceServerMessage,
} from './researchState';

export interface ResearchSnapshot {
  runId: number;
  researchId: string;
  question: string;
  answer: string;
  orderedData: Data[];
  paths: Record<string, string>;
  reportType: string;
  sessionId: string;
  parentResearchId?: string;
}

export interface WebSocketCallbacks {
  onComplete?: (snapshot: ResearchSnapshot) => void;
  onError?: (message: string) => void;
  onWarning?: (message: string) => void;
}

interface ActiveRun {
  id: number;
  researchId: string;
  sessionId: string;
  parentResearchId: string | null;
  question: string;
  reportType: string;
  state: ResearchState;
  socket: WebSocket | null;
  closedByClient: boolean;
}

const createResearchId = (runId: number): string => {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `research-${Date.now()}-${runId}`;
};

export const useWebSocket = (
  setOrderedData: React.Dispatch<React.SetStateAction<Data[]>>,
  setAnswer: React.Dispatch<React.SetStateAction<string>>,
  setLoading: React.Dispatch<React.SetStateAction<boolean>>,
  setShowHumanFeedback: React.Dispatch<React.SetStateAction<boolean>>,
  setQuestionForHuman: React.Dispatch<React.SetStateAction<string | false>>,
  callbacks?: WebSocketCallbacks
) => {
  const [socket, setSocket] = useState<WebSocket | null>(null);
  const [status, setStatus] = useState<ResearchStatus>('ready');
  const runRef = useRef<ActiveRun | null>(null);
  const runCounterRef = useRef(0);
  const heartbeatInterval = useRef<number | null>(null);
  const callbacksRef = useRef<WebSocketCallbacks | undefined>(callbacks);

  useEffect(() => {
    callbacksRef.current = callbacks;
  });

  const clearHeartbeat = useCallback(() => {
    if (heartbeatInterval.current !== null) {
      window.clearInterval(heartbeatInterval.current);
      heartbeatInterval.current = null;
    }
  }, []);

  const publish = useCallback((run: ActiveRun) => {
    setAnswer(run.state.answer);
    setOrderedData(run.state.orderedData);
    setStatus(run.state.status);
  }, [setAnswer, setOrderedData]);

  const applyEffects = useCallback((run: ActiveRun, effects: ResearchEffect[]) => {
    for (const effect of effects) {
      if (effect.type === 'complete') {
        setLoading(false);
        callbacksRef.current?.onComplete?.({
          runId: run.id,
          researchId: run.researchId,
          question: run.question,
          answer: run.state.answer,
          orderedData: run.state.orderedData,
          paths: effect.paths,
          reportType: run.reportType,
          sessionId: run.sessionId,
          ...(run.parentResearchId ? { parentResearchId: run.parentResearchId } : {}),
        });
      } else if (effect.type === 'failed') {
        setLoading(false);
        callbacksRef.current?.onError?.(effect.message);
      } else if (effect.type === 'warning') {
        callbacksRef.current?.onWarning?.(effect.message);
      } else if (effect.type === 'parse_error') {
        callbacksRef.current?.onWarning?.('收到无法解析的研究消息，已保留当前内容');
      } else if (effect.type === 'human_feedback') {
        setQuestionForHuman(effect.question);
        setShowHumanFeedback(true);
      }
    }
  }, [setLoading, setQuestionForHuman, setShowHumanFeedback]);

  const applyReduction = useCallback((run: ActiveRun, reduction: ReturnType<typeof reduceServerMessage>) => {
    run.state = reduction.state;
    publish(run);
    applyEffects(run, reduction.effects);
  }, [applyEffects, publish]);

  const endRun = useCallback((run: ActiveRun) => {
    clearHeartbeat();
    try {
      if (run.socket && run.socket.readyState <= WebSocket.OPEN) {
        run.socket.close(1000, 'run finished');
      }
    } catch (error) {
      console.warn('Failed to close finished WebSocket:', error);
    }
  }, [clearHeartbeat]);

  const startHeartbeat = useCallback((run: ActiveRun) => {
    clearHeartbeat();
    heartbeatInterval.current = window.setInterval(() => {
      if (runRef.current !== run) {
        clearHeartbeat();
        return;
      }
      if (run.socket?.readyState === WebSocket.OPEN) {
        run.socket.send('ping');
      }
    }, 30000);
  }, [clearHeartbeat]);

  const initializeWebSocket = useCallback((
    promptValue: string,
    chatBoxSettings: ChatBoxSettings,
    context?: ResearchSessionContext
  ) => {
    const question = promptValue.trim();
    if (!question) {
      callbacksRef.current?.onError?.('请输入研究问题');
      return;
    }

    const previousRun = runRef.current;
    if (previousRun) {
      previousRun.closedByClient = true;
      clearHeartbeat();
      try {
        if (previousRun.socket && previousRun.socket.readyState <= WebSocket.OPEN) {
          previousRun.socket.close(1000, 'new research requested');
        }
      } catch (error) {
        console.warn('Failed to close previous WebSocket:', error);
      }
    }

    const resolution = resolveBackendHost();
    if (resolution.error) {
      runRef.current = null;
      setSocket(null);
      setStatus('failed');
      setLoading(false);
      callbacksRef.current?.onError?.(resolution.error);
      return;
    }

    const wsUrl = buildWebSocketUrl(resolution.host);
    if ('error' in wsUrl) {
      runRef.current = null;
      setSocket(null);
      setStatus('failed');
      setLoading(false);
      callbacksRef.current?.onError?.(wsUrl.error);
      return;
    }

    const runId = ++runCounterRef.current;
    const researchId = createResearchId(runId);
    const session = resolveRunSessionContext(researchId, context);
    const run: ActiveRun = {
      id: runId,
      researchId,
      sessionId: session.sessionId,
      parentResearchId: session.parentResearchId,
      question,
      reportType: chatBoxSettings.report_type,
      state: createConnectingState(question),
      socket: null,
      closedByClient: false,
    };
    runRef.current = run;
    setStatus('connecting');
    setLoading(true);

    let newSocket: WebSocket;
    try {
      newSocket = new WebSocket(wsUrl.url);
    } catch (error) {
      const reduction = markTransportError(run.state);
      run.state = reduction.state;
      publish(run);
      applyEffects(run, reduction.effects);
      return;
    }

    run.socket = newSocket;
    setSocket(newSocket);

    newSocket.onopen = () => {
      if (runRef.current !== run || run.closedByClient) return;

      run.state = markConnected(run.state);
      publish(run);

      let domains: string[] = [];
      try {
        const storedDomains = JSON.parse(localStorage.getItem('domainFilters') || '[]');
        if (Array.isArray(storedDomains)) {
          domains = storedDomains
            .map((domain: unknown) => {
              if (typeof domain === 'string') return domain;
              if (domain && typeof domain === 'object' && 'value' in domain) {
                return String((domain as { value: unknown }).value);
              }
              return '';
            })
            .filter((domain: string) => domain.length > 0);
        }
      } catch (error) {
        console.warn('Failed to parse domain filters:', error);
      }

      const { report_type, report_source, tone, mcp_enabled, mcp_configs, mcp_strategy } = chatBoxSettings;
      const dataToSend = {
        task: question,
        report_type,
        report_source,
        tone,
        query_domains: domains,
        mcp_enabled: mcp_enabled || false,
        mcp_strategy: mcp_strategy || 'fast',
        mcp_configs: mcp_configs || [],
        research_id: run.researchId,
        session_id: run.sessionId,
        ...(run.parentResearchId ? { parent_research_id: run.parentResearchId } : {}),
      };

      try {
        newSocket.send(`start ${JSON.stringify(dataToSend)}`);
        startHeartbeat(run);
      } catch (error) {
        console.error('Failed to send research start message:', error);
        const reduction = markTransportError(run.state);
        run.state = reduction.state;
        publish(run);
        applyEffects(run, reduction.effects);
      }
    };

    newSocket.onmessage = (event) => {
      if (runRef.current !== run || run.closedByClient) return;
      if (typeof event.data !== 'string') {
        callbacksRef.current?.onWarning?.('收到无法解析的研究消息，已保留当前内容');
        return;
      }

      const reduction = reduceServerMessage(run.state, event.data);
      applyReduction(run, reduction);
      if (run.state.finished) {
        endRun(run);
      }
    };

    newSocket.onclose = () => {
      if (runRef.current !== run) return;
      clearHeartbeat();
      setSocket(null);
      if (run.closedByClient) return;

      const reduction = markConnectionClosed(run.state);
      applyReduction(run, reduction);
    };

    newSocket.onerror = () => {
      if (runRef.current !== run || run.closedByClient) return;
      const reduction = markTransportError(run.state);
      applyReduction(run, reduction);
    };
  }, [applyEffects, applyReduction, clearHeartbeat, endRun, publish, setLoading, startHeartbeat]);

  const stopResearch = useCallback(() => {
    const run = runRef.current;
    if (!run) {
      setLoading(false);
      return;
    }

    if (!run.state.finished) {
      run.state = markStopped(run.state);
      publish(run);
    }

    run.closedByClient = true;
    clearHeartbeat();
    try {
      if (run.socket && run.socket.readyState <= WebSocket.OPEN) {
        run.socket.close(1000, 'stopped by user');
      }
    } catch (error) {
      console.warn('Failed to close stopped WebSocket:', error);
    }
    setSocket(null);
    setLoading(false);
  }, [clearHeartbeat, publish, setLoading]);

  useEffect(() => {
    return () => {
      const run = runRef.current;
      if (!run) return;
      run.closedByClient = true;
      clearHeartbeat();
      try {
        if (run.socket && run.socket.readyState <= WebSocket.OPEN) {
          run.socket.close(1000, 'component unmounted');
        }
      } catch (error) {
        console.warn('Failed to close WebSocket on unmount:', error);
      }
      runRef.current = null;
    };
  }, [clearHeartbeat]);

  return { socket, setSocket, initializeWebSocket, stopResearch, status };
};
