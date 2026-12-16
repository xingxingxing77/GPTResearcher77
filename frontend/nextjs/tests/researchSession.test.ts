import test from 'node:test';
import assert from 'node:assert/strict';
import {
  PENDING_CONTINUE_KEY,
  buildContinueRequest,
  consumePendingContinueRequest,
  resolveReportSessionId,
  resolveRunSessionContext,
  stageContinueRequest,
} from '../helpers/researchSession';

const makeStorage = () => {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => (values.has(key) ? values.get(key)! : null),
    setItem: (key: string, value: string) => {
      values.set(key, value);
    },
    removeItem: (key: string) => {
      values.delete(key);
    },
  };
};

test('resolveReportSessionId uses stored session_id and falls back to report id', () => {
  assert.equal(resolveReportSessionId({ id: 'report-1', session_id: 'session-9' }), 'session-9');
  assert.equal(resolveReportSessionId({ id: 'report-1' }), 'report-1');
  assert.equal(resolveReportSessionId({ id: 'report-1', session_id: '   ' }), 'report-1');
  assert.equal(resolveReportSessionId(null), '');
});

test('resolveRunSessionContext keeps new research in its own session and inherits continuation context', () => {
  assert.deepEqual(resolveRunSessionContext('research-1'), {
    sessionId: 'research-1',
    parentResearchId: null,
  });
  assert.deepEqual(
    resolveRunSessionContext('research-2', { sessionId: 'session-1', parentResearchId: 'research-1' }),
    {
      sessionId: 'session-1',
      parentResearchId: 'research-1',
    }
  );
  assert.deepEqual(
    resolveRunSessionContext('research-2', { sessionId: '  ', parentResearchId: '  ' }),
    {
      sessionId: 'research-2',
      parentResearchId: null,
    }
  );
});

test('buildContinueRequest falls back to report id for legacy reports and rejects blank questions', () => {
  assert.deepEqual(buildContinueRequest({ id: 'legacy-1' }, '  新问题  '), {
    question: '新问题',
    sessionId: 'legacy-1',
    parentResearchId: 'legacy-1',
  });
  assert.deepEqual(buildContinueRequest({ id: 'report-2', session_id: 'session-1' }, '继续追问'), {
    question: '继续追问',
    sessionId: 'session-1',
    parentResearchId: 'report-2',
  });
  assert.equal(buildContinueRequest({ id: 'report-2' }, '   '), null);
});

test('stageContinueRequest and consumePendingContinueRequest round-trip once', () => {
  const storage = makeStorage();
  const request = { question: '继续研究', sessionId: 'session-1', parentResearchId: 'report-1' };
  assert.equal(stageContinueRequest(request, storage), true);
  assert.ok(storage.getItem(PENDING_CONTINUE_KEY));
  assert.deepEqual(consumePendingContinueRequest(storage), request);
  assert.equal(consumePendingContinueRequest(storage), null);
});

test('consumePendingContinueRequest rejects malformed payloads and clears them', () => {
  const storage = makeStorage();
  storage.setItem(PENDING_CONTINUE_KEY, '{bad json');
  assert.equal(consumePendingContinueRequest(storage), null);
  assert.equal(storage.getItem(PENDING_CONTINUE_KEY), null);

  storage.setItem(
    PENDING_CONTINUE_KEY,
    JSON.stringify({ question: '', sessionId: 's1', parentResearchId: 'p1' })
  );
  assert.equal(consumePendingContinueRequest(storage), null);
  assert.equal(storage.getItem(PENDING_CONTINUE_KEY), null);
});
