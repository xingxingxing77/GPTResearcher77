import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildBackendUrl,
  buildWebSocketUrl,
  normalizeBackendUrl,
  rewriteLocalOutputUrls,
} from '../helpers/backendUrl';

test('normalizes backend URLs and strips trailing slashes', () => {
  assert.deepEqual(normalizeBackendUrl(' http://127.0.0.1:8000/ '), { url: 'http://127.0.0.1:8000' });
  assert.deepEqual(normalizeBackendUrl('https://example.com/api///'), { url: 'https://example.com/api' });
});

test('rejects unsupported or malformed backend URLs', () => {
  for (const raw of ['', 'ftp://example.com', 'not a url', 'http://example.com/?a=1', 'http://example.com/#x']) {
    const result = normalizeBackendUrl(raw);
    assert.ok('error' in result, `${raw} should be rejected`);
  }
});

test('builds ws and wss endpoints from the resolved backend', () => {
  assert.deepEqual(buildWebSocketUrl('http://127.0.0.1:8000'), { url: 'ws://127.0.0.1:8000/ws' });
  assert.deepEqual(buildWebSocketUrl('https://example.com'), { url: 'wss://example.com/ws' });
  assert.deepEqual(buildWebSocketUrl('https://example.com/api/'), { url: 'wss://example.com/api/ws' });
  assert.ok('error' in buildWebSocketUrl('ftp://example.com'));
});

test('builds API URLs without dropping the backend path prefix', () => {
  assert.equal(buildBackendUrl('http://127.0.0.1:8000', '/api/chat'), 'http://127.0.0.1:8000/api/chat');
  assert.equal(buildBackendUrl('https://example.com/base/', 'api/chat'), 'https://example.com/base/api/chat');
});

test('rewrites only local outputs assets', () => {
  const html = [
    '<img src="/outputs/a.png" alt="a">',
    '<img src="https://cdn.example.com/b.png">',
    '<a href="/outputs/report.pdf">pdf</a>',
    '<source src="/outputs/c.webp">',
  ].join('');
  const rewritten = rewriteLocalOutputUrls(html, 'http://127.0.0.1:8000');
  assert.ok(rewritten.includes('src="http://127.0.0.1:8000/outputs/a.png"'));
  assert.ok(rewritten.includes('src="https://cdn.example.com/b.png"'));
  assert.ok(rewritten.includes('href="http://127.0.0.1:8000/outputs/report.pdf"'));
  assert.ok(rewritten.includes('src="http://127.0.0.1:8000/outputs/c.webp"'));
});

test('leaves HTML untouched when no backend host is available', () => {
  const html = '<img src="/outputs/a.png">';
  assert.equal(rewriteLocalOutputUrls(html, ''), html);
});
