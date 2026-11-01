import type { Data, ErrorData } from '../types/data';

/**
 * 研究流程在前端的状态。
 * 正常路径：ready → connecting → researching → writing → completed。
 * 四个终态：completed、failed、disconnected、stopped，均由 finished 标记锁定，
 * 进入终态后再收到服务端消息一律忽略（见 reduceServerMessage 首行）。
 */
export type ResearchStatus =
  | 'ready'          // 初始值，还没发起过研究
  | 'connecting'     // 已调用 initializeWebSocket，正在建立 WebSocket
  | 'researching'    // onopen 成功后由 markConnected 置位，过程日志持续到达
  | 'writing'        // 收到 type=report / report_complete，报告正文开始返回
  | 'completed'      // 收到 type=path（pdf/docx/md/json 路径），正常结束
  | 'failed'         // 收到 type=error、logs/error，或后端地址解析与连接出错
  | 'disconnected'   // 连接在 finished 之前关闭，研究未完成
  | 'stopped';       // 用户点停止，stopResearch 调 markStopped 置位

export interface ResearchState {
  status: ResearchStatus;
  answer: string;
  orderedData: Data[];
  paths: Record<string, string>;
  finished: boolean;
}

export type ResearchEffect =
  | { type: 'complete'; paths: Record<string, string> }
  | { type: 'failed'; message: string; reason: 'failed' | 'disconnected' }
  | { type: 'warning'; message: string }
  | { type: 'parse_error'; raw: string }
  | { type: 'human_feedback'; question: string };

export interface ResearchReduction {
  state: ResearchState;
  effects: ResearchEffect[];
}

export const createConnectingState = (question: string): ResearchState => ({
  status: 'connecting',
  answer: '',
  orderedData: [{ type: 'question', content: question }],
  paths: {},
  finished: false,
});

const emptyReduction = (state: ResearchState): ResearchReduction => ({ state, effects: [] });

const errorItem = (message: string): ErrorData => ({
  type: 'error',
  content: 'error',
  output: message,
});

const fail = (
  state: ResearchState,
  message: string,
  reason: 'failed' | 'disconnected',
): ResearchReduction => {
  if (state.finished) return emptyReduction(state);
  return {
    state: {
      ...state,
      status: reason === 'disconnected' ? 'disconnected' : 'failed',
      finished: true,
      orderedData: [...state.orderedData, errorItem(message)],
    },
    effects: [{ type: 'failed', message, reason }],
  };
};

const messageFrom = (data: any, fallback: string): string => {
  if (typeof data?.output === 'string' && data.output.trim()) return data.output;
  if (typeof data?.content === 'string' && data.content.trim()) return data.content;
  return fallback;
};

export const normalizePaths = (output: unknown): Record<string, string> => {
  if (!output || typeof output !== 'object' || Array.isArray(output)) return {};
  const paths: Record<string, string> = {};
  for (const [key, value] of Object.entries(output as Record<string, unknown>)) {
    if (typeof value === 'string') {
      paths[key] = value;
    }
  }
  return paths;
};

export const reduceServerMessage = (state: ResearchState, raw: string): ResearchReduction => {
  if (state.finished) return emptyReduction(state);
  if (raw === 'pong') return emptyReduction(state);

  let data: any;
  try {
    data = JSON.parse(raw);
  } catch {
    return {
      state,
      effects: [{ type: 'parse_error', raw: raw.slice(0, 200) }],
    };
  }

  if (!data || typeof data !== 'object') {
    return {
      state,
      effects: [{ type: 'parse_error', raw: raw.slice(0, 200) }],
    };
  }

  if (data.type === 'error') {
    return fail(state, messageFrom(data, '研究过程出错'), 'failed');
  }

  if (data.type === 'human_feedback' && data.content === 'request') {
    return {
      state,
      effects: [{ type: 'human_feedback', question: String(data.output ?? '') }],
    };
  }

  if (data.type === 'report') {
    const output = typeof data.output === 'string' ? data.output : '';
    return {
      state: {
        ...state,
        status: 'writing',
        answer: state.answer + output,
        orderedData: [...state.orderedData, data as Data],
      },
      effects: [],
    };
  }

  if (data.type === 'report_complete') {
    const output = typeof data.output === 'string' ? data.output : '';
    return {
      state: {
        ...state,
        status: 'writing',
        answer: output,
        orderedData: [...state.orderedData, data as Data],
      },
      effects: [],
    };
  }

  if (data.type === 'path') {
    const paths = normalizePaths(data.output);
    return {
      state: {
        ...state,
        status: 'completed',
        finished: true,
        paths,
        orderedData: [...state.orderedData, data as Data],
      },
      effects: [{ type: 'complete', paths }],
    };
  }

  if (data.type === 'logs' && data.content === 'error') {
    return fail(state, messageFrom(data, '研究过程出错'), 'failed');
  }

  if (data.type === 'logs' && data.content === 'warning') {
    return {
      state: {
        ...state,
        orderedData: [...state.orderedData, data as Data],
      },
      effects: [{ type: 'warning', message: messageFrom(data, '研究过程出现警告') }],
    };
  }

  return {
    state: {
      ...state,
      orderedData: [...state.orderedData, data as Data],
    },
    effects: [],
  };
};

export const markConnected = (state: ResearchState): ResearchState => {
  if (state.finished) return state;
  return { ...state, status: 'researching' };
};

export const markStopped = (state: ResearchState): ResearchState => {
  if (state.finished) return state;
  return { ...state, status: 'stopped', finished: true };
};

export const markConnectionClosed = (state: ResearchState): ResearchReduction => {
  if (state.finished) return emptyReduction(state);
  return fail(state, '连接已断开，研究未完成', 'disconnected');
};

export const markTransportError = (state: ResearchState): ResearchReduction => {
  if (state.finished) return emptyReduction(state);
  return fail(state, 'WebSocket 连接出错，研究未完成', 'failed');
};
