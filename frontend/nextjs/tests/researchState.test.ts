import test from 'node:test';
import assert from 'node:assert/strict';
import {
  createConnectingState,
  markConnected,
  markConnectionClosed,
  markStopped,
  markTransportError,
  normalizePaths,
  reduceServerMessage,
} from '../hooks/researchState';

const consume = (state: ReturnType<typeof createConnectingState>, raw: string) =>
  reduceServerMessage(state, raw);

test('report fragments append in order and report_complete replaces the answer', () => {
  let state = createConnectingState('question');
  let result = consume(state, JSON.stringify({ type: 'report', output: 'part-1 ' }));
  state = result.state;
  result = consume(state, JSON.stringify({ type: 'report', output: 'part-2' }));
  state = result.state;
  assert.equal(state.answer, 'part-1 part-2');

  result = consume(state, JSON.stringify({ type: 'report_complete', output: 'final with image' }));
  state = result.state;
  assert.equal(state.answer, 'final with image');
  assert.equal(state.finished, false);
  assert.equal(result.effects.length, 0);
});

test('path completes the run, exposes only string paths, and fires once', () => {
  let state = createConnectingState('question');
  state = consume(state, JSON.stringify({ type: 'report', output: 'partial' })).state;

  const first = consume(state, JSON.stringify({ type: 'path', output: { pdf: 'outputs/a.pdf', docx: '', json: 3 } }));
  assert.equal(first.state.status, 'completed');
  assert.equal(first.state.finished, true);
  assert.deepEqual(first.state.paths, { pdf: 'outputs/a.pdf', docx: '' });
  assert.equal(first.effects.length, 1);
  assert.equal(first.effects[0].type, 'complete');

  const second = consume(first.state, JSON.stringify({ type: 'path', output: { md: 'outputs/a.md' } }));
  assert.equal(second.effects.length, 0);
  assert.deepEqual(second.state.paths, { pdf: 'outputs/a.pdf', docx: '' });
});

test('both error shapes fail the run and keep partial content', () => {
  for (const payload of [
    { type: 'error', output: 'boom' },
    { type: 'logs', content: 'error', output: 'boom' },
  ]) {
    let state = createConnectingState('question');
    state = consume(state, JSON.stringify({ type: 'report', output: 'kept' })).state;
    const result = consume(state, JSON.stringify(payload));
    assert.equal(result.state.status, 'failed');
    assert.equal(result.state.finished, true);
    assert.equal(result.state.answer, 'kept');
    assert.equal(result.effects[0].type, 'failed');
    assert.equal(result.effects[0].type === 'failed' && result.effects[0].message, 'boom');
    assert.ok(result.state.orderedData.some(item => item.type === 'error'));
  }
});

test('warnings do not finish a running task', () => {
  const state = createConnectingState('question');
  const result = consume(state, JSON.stringify({ type: 'logs', content: 'warning', output: 'slow down' }));
  assert.equal(result.state.finished, false);
  assert.equal(result.state.status, 'connecting');
  assert.equal(result.effects[0].type, 'warning');
});

test('pong, unknown events, and invalid JSON keep the run alive', () => {
  const state = createConnectingState('question');
  assert.deepEqual(consume(state, 'pong').effects, []);

  const unknown = consume(state, JSON.stringify({ type: 'mystery', output: 'diagnostic' }));
  assert.equal(unknown.state.finished, false);
  assert.equal(unknown.state.orderedData.length, 2);

  const invalid = consume(state, '{not-json');
  assert.equal(invalid.state.finished, false);
  assert.equal(invalid.effects[0].type, 'parse_error');
});

test('closing before completion disconnects, after completion is ignored', () => {
  let state = markConnected(createConnectingState('question'));
  const before = markConnectionClosed(state);
  assert.equal(before.state.status, 'disconnected');
  assert.equal(before.state.finished, true);
  assert.equal(before.effects[0].type, 'failed');

  const completed = consume(state, JSON.stringify({ type: 'path', output: { pdf: 'a.pdf' } })).state;
  const after = markConnectionClosed(completed);
  assert.equal(after.effects.length, 0);
  assert.equal(after.state.status, 'completed');
});

test('transport errors and user stops are terminal', () => {
  const failed = markTransportError(createConnectingState('question'));
  assert.equal(failed.state.status, 'failed');
  assert.equal(failed.effects[0].type, 'failed');

  const stopped = markStopped(markConnected(createConnectingState('question')));
  assert.equal(stopped.status, 'stopped');
  assert.equal(stopped.finished, true);
});

test('normalizePaths ignores non-string values and non-object payloads', () => {
  assert.deepEqual(normalizePaths({ pdf: 'a.pdf', docx: null, json: 1 }), { pdf: 'a.pdf' });
  assert.deepEqual(normalizePaths('outputs/a.pdf'), {});
  assert.deepEqual(normalizePaths(['a']), {});
});
