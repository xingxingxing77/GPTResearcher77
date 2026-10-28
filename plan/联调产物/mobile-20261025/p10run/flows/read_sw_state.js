const s = window.__swState || {};
return JSON.stringify({
  ready: s.ready, controller: s.controller, precacheCount: s.precacheCount,
  buildId: s.buildId, buildManifestOk: s.buildManifestOk,
  cssNoStore: s.cssNoStore, cssInPrecache: s.cssInPrecache, chunkNoStore: s.chunkNoStore,
  cacheNames: s.caches, errors: s.errors,
  wmRoot: !!document.querySelector('.wm-root'), legacyHeader: !!document.querySelector('header.fixed'),
  h1: document.querySelector('h1') ? document.querySelector('h1').innerText.slice(0, 30) : null
});
