export const DEFAULT_BACKEND_URL = 'http://localhost:8000';

export type BackendHostSource =
  | 'localStorage'
  | 'query'
  | 'env'
  | 'legacy-env'
  | 'langgraph'
  | 'default';

export interface BackendHostResolution {
  host: string;
  source: BackendHostSource;
  error?: string;
}

interface GetHostParams {
  purpose?: string;
}

type ParsedBackendUrl = { url: string } | { error: string };

export const normalizeBackendUrl = (raw: string): ParsedBackendUrl => {
  const trimmed = (raw || '').trim();
  if (!trimmed) {
    return { error: '后端地址为空' };
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return { error: `后端地址无效：${trimmed}` };
  }

  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return { error: '后端地址必须以 http:// 或 https:// 开头' };
  }
  if (!parsed.hostname) {
    return { error: '后端地址缺少主机名' };
  }
  if (parsed.search || parsed.hash) {
    return { error: '后端地址不能包含查询参数或锚点' };
  }

  const path = parsed.pathname.replace(/\/+$/, '');
  return { url: `${parsed.protocol}//${parsed.host}${path}` };
};

export const resolveBackendHost = ({ purpose }: GetHostParams = {}): BackendHostResolution => {
  if (typeof window === 'undefined') {
    return { host: '', source: 'default', error: '后端地址只能在浏览器中解析' };
  }

  const candidates: Array<[BackendHostSource, string | null]> = [
    ['localStorage', localStorage.getItem('GPTR_API_URL')],
    ['query', new URLSearchParams(window.location.search).get('GPTR_API_URL')],
    ['env', process.env.NEXT_PUBLIC_GPTR_API_URL || null],
    ['legacy-env', process.env.REACT_APP_GPTR_API_URL || null],
  ];

  for (const [source, raw] of candidates) {
    if (raw && raw.trim()) {
      const parsed = normalizeBackendUrl(raw);
      if ('error' in parsed) {
        return { host: '', source, error: parsed.error };
      }
      return { host: parsed.url, source };
    }
  }

  const hostname = window.location.hostname;
  const isLocalhost = hostname === 'localhost' || hostname === '127.0.0.1' || hostname === '::1';

  if (purpose === 'langgraph-gui') {
    return {
      host: isLocalhost ? 'http%3A%2F%2F127.0.0.1%3A8123' : `https://${window.location.host}`,
      source: 'langgraph',
    };
  }

  return {
    host: isLocalhost ? DEFAULT_BACKEND_URL : window.location.origin,
    source: 'default',
  };
};

export const getHost = (params: GetHostParams = {}): string => resolveBackendHost(params).host;

export const buildBackendUrl = (host: string, path: string): string => {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${host.replace(/\/+$/, '')}${normalizedPath}`;
};

export const buildWebSocketUrl = (host: string): { url: string } | { error: string } => {
  const parsed = normalizeBackendUrl(host);
  if ('error' in parsed) {
    return { error: parsed.error };
  }

  const url = new URL(parsed.url);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  url.pathname = `${url.pathname.replace(/\/+$/, '')}/ws`;
  return { url: url.toString() };
};

export const rewriteLocalOutputUrls = (html: string, host: string): string => {
  if (!host || !html) return html;
  const base = host.replace(/\/+$/, '');
  return html
    .replace(/(<img\b[^>]*\bsrc=")\/outputs\//gi, `$1${base}/outputs/`)
    .replace(/(<source\b[^>]*\bsrc=")\/outputs\//gi, `$1${base}/outputs/`)
    .replace(/(<a\b[^>]*\bhref=")\/outputs\//gi, `$1${base}/outputs/`);
};
