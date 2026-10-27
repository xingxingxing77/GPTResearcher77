export {
  DEFAULT_BACKEND_URL,
  buildBackendUrl,
  buildWebSocketUrl,
  getHost,
  normalizeBackendUrl,
  resolveBackendHost,
  rewriteLocalOutputUrls,
} from './backendUrl';

export type { BackendHostResolution, BackendHostSource } from './backendUrl';
