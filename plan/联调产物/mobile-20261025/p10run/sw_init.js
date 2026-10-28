window.__swState = { ready: false, controller: false, caches: [], precacheCount: 0, buildId: null, buildManifestOk: null, cssNoStore: null, cssInPrecache: null, chunkNoStore: null, errors: [] };
(async () => {
  try { await navigator.serviceWorker.ready; window.__swState.ready = true; }
  catch (e) { window.__swState.errors.push('ready:' + String(e).slice(0, 80)); }
  const check = async () => {
    try {
      window.__swState.controller = !!navigator.serviceWorker.controller;
      const names = await caches.keys();
      window.__swState.caches = names;
      let count = 0;
      for (const n of names) {
        if (n.includes('precache')) {
          const c = await caches.open(n);
          count += (await c.keys()).length;
        }
      }
      window.__swState.precacheCount = count;
      const html = await (await fetch('/', { cache: 'no-store' })).text();
      const bid = html.match(/buildId\?":\?"([A-Za-z0-9_-]+)/);
      const css = html.match(/\/_next\/static\/css\/[a-z0-9]+\.css/);
      const chunk = html.match(/\/_next\/static\/chunks\/main-app-[a-z0-9]+\.js/);
      if (bid && !window.__swState.buildId) {
        window.__swState.buildId = bid[1];
        window.__swState.buildManifestOk = (await fetch('/_next/static/' + bid[1] + '/_buildManifest.js')).status;
      }
      if (css) {
        const href = css[0];
        window.__swState.cssNoStore = (await fetch(href, { cache: 'no-store' })).status;
        window.__swState.cssInPrecache = !!(await caches.match(href));
      }
      if (chunk) {
        window.__swState.chunkNoStore = (await fetch(chunk[0], { cache: 'no-store' })).status;
      }
    } catch (e) { window.__swState.errors.push(String(e).slice(0, 80)); }
    setTimeout(check, 2500);
  };
  check();
})();
