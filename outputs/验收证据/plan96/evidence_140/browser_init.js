(() => {
  try {
    localStorage.setItem('GPTR_API_URL', 'http://127.0.0.1:8100');
  } catch (e) {}

  if (window.__plan96Hooked) return;
  window.__plan96Hooked = true;

  const STORAGE_KEY = 'plan96_events';
  let events = [];
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) events = parsed;
    }
  } catch (e) {
    events = [];
  }

  const persist = () => {
    try {
      sessionStorage.setItem(STORAGE_KEY, JSON.stringify(events));
    } catch (e) {}
  };
  const record = (entry) => {
    try {
      events.push({
        at: new Date().toISOString(),
        page: location.pathname + location.search,
        ...entry,
      });
      persist();
    } catch (e) {}
  };

  window.__plan96Reset = () => {
    events = [];
    persist();
    return true;
  };
  window.__plan96Dump = () => JSON.stringify(events);

  const OrigWebSocket = window.WebSocket;
  function WrappedWebSocket(url, protocols) {
    const ws = protocols === undefined ? new OrigWebSocket(url) : new OrigWebSocket(url, protocols);
    const wsUrl = String(url);
    if (wsUrl.includes('/ws')) {
      record({ kind: 'ws_open', url: wsUrl });
      const originalSend = ws.send.bind(ws);
      ws.send = function (data) {
        try {
          if (typeof data === 'string' && data !== 'ping') {
            record({ kind: 'ws_send', url: wsUrl, data: data.slice(0, 20000) });
          }
        } catch (e) {}
        return originalSend(data);
      };
      ws.addEventListener('message', (event) => {
        try {
          if (typeof event.data === 'string' && event.data !== 'pong') {
            record({ kind: 'ws_recv', url: wsUrl, data: event.data.slice(0, 4000) });
          }
        } catch (e) {}
      });
    }
    return ws;
  }
  WrappedWebSocket.prototype = OrigWebSocket.prototype;
  WrappedWebSocket.CONNECTING = OrigWebSocket.CONNECTING;
  WrappedWebSocket.OPEN = OrigWebSocket.OPEN;
  WrappedWebSocket.CLOSING = OrigWebSocket.CLOSING;
  WrappedWebSocket.CLOSED = OrigWebSocket.CLOSED;
  window.WebSocket = WrappedWebSocket;

  const originalFetch = window.fetch.bind(window);
  window.fetch = async function (input, init) {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    const method = (init && init.method) || 'GET';
    const body = init && typeof init.body === 'string' ? init.body.slice(0, 20000) : undefined;
    const response = await originalFetch(input, init);
    if (String(url).includes('/api/')) {
      let text = '';
      try {
        const clone = response.clone();
        text = (await clone.text()).slice(0, 20000);
      } catch (e) {}
      record({
        kind: 'fetch',
        url: String(url),
        method,
        body,
        status: response.status,
        response: text,
      });
    }
    return response;
  };
})();
