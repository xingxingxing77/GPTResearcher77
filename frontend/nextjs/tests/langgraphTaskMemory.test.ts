import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildLanggraphGraphInput,
  buildLanggraphSnapshotRequest,
  buildTaskMemoryReuseUrl,
  extractReusePayload,
  fetchLanggraphReusePayload,
  submitLanggraphSnapshot,
} from '../helpers/langgraphTaskMemory';

test('buildTaskMemoryReuseUrl encodes session and parent fields and skips blanks', () => {
  const url = buildTaskMemoryReuseUrl('http://127.0.0.1:8100', {
    sessionId: ' session-1 ',
    parentResearchId: 'parent-1',
    excludeResearchId: '',
  });
  assert.equal(
    url,
    'http://127.0.0.1:8100/api/task-memory/reuse?session_id=session-1&parent_research_id=parent-1'
  );
  assert.equal(
    buildTaskMemoryReuseUrl('http://127.0.0.1:8100/', { sessionId: 's 1' }),
    'http://127.0.0.1:8100/api/task-memory/reuse?session_id=s+1'
  );
});

test('extractReusePayload only accepts an object payload and fetch tolerates failures', async () => {
  assert.equal(extractReusePayload(null), null);
  assert.equal(extractReusePayload({ reuse: [] }), null);
  assert.deepEqual(extractReusePayload({ reuse: { enabled: true, evidence: [] } }), {
    enabled: true,
    evidence: [],
  });

  const calls: string[] = [];
  const okFetch = async (input: string) => {
    calls.push(input);
    return {
      ok: true,
      json: async () => ({ reuse: { enabled: true, evidence: [] } }),
    };
  };
  const payload = await fetchLanggraphReusePayload(
    'http://127.0.0.1:8100',
    { sessionId: 'session-1', parentResearchId: 'parent-1', excludeResearchId: 'next-1' },
    okFetch
  );
  assert.deepEqual(payload, { enabled: true, evidence: [] });
  assert.equal(calls.length, 1);
  assert.ok(calls[0].includes('exclude_research_id=next-1'));

  const failingFetch = async () => {
    throw new Error('network');
  };
  assert.equal(
    await fetchLanggraphReusePayload('http://127.0.0.1:8100', { sessionId: 's' }, failingFetch),
    null
  );
  assert.equal(
    await fetchLanggraphReusePayload('', { sessionId: 's' }, okFetch),
    null
  );
});

test('buildLanggraphGraphInput adds query, identity and reuse payload without mutating base task', () => {
  const baseTask = {
    task: { query: 'old', source: 'web', max_sections: 1 },
    initial_research: 'placeholder',
  };
  const reusePayload = { enabled: true, evidence: [{ citation_id: 1, text: 'alpha beta' }] };
  const input = buildLanggraphGraphInput(baseTask, {
    query: 'new question',
    reportSource: 'local',
    researchId: 'research-2',
    sessionId: 'session-1',
    parentResearchId: 'research-1',
    reusePayload,
  });

  assert.equal(baseTask.task.query, 'old');
  assert.equal(baseTask.task.source, 'web');
  assert.deepEqual(input, {
    task: {
      query: 'new question',
      source: 'local',
      max_sections: 1,
      research_id: 'research-2',
      session_id: 'session-1',
      parent_research_id: 'research-1',
      session_reuse: reusePayload,
    },
  });
  assert.equal('session_reuse' in (input.task as Record<string, unknown>), true);

  const plain = buildLanggraphGraphInput(
    { task: { query: 'old' } },
    { query: 'q2', reportSource: 'web', researchId: 'r1', sessionId: 'r1' }
  );
  const taskFields = plain.task as Record<string, unknown>;
  assert.equal(taskFields.research_id, 'r1');
  assert.equal(taskFields.session_id, 'r1');
  assert.equal('parent_research_id' in taskFields, false);
  assert.equal('session_reuse' in taskFields, false);
});

test('buildLanggraphSnapshotRequest carries research and session fields', () => {
  const snapshot = { version: 1, evidence: [], truncated: false };
  assert.deepEqual(
    buildLanggraphSnapshotRequest(
      { researchId: 'research-2', sessionId: 'session-1', parentResearchId: 'research-1' },
      snapshot
    ),
    {
      research_id: 'research-2',
      session_id: 'session-1',
      parent_research_id: 'research-1',
      snapshot,
    }
  );
  assert.deepEqual(
    buildLanggraphSnapshotRequest({ researchId: 'research-2' }, snapshot),
    { research_id: 'research-2', session_id: 'research-2', snapshot }
  );
  assert.equal(buildLanggraphSnapshotRequest({ researchId: '' }, snapshot), null);
  assert.equal(buildLanggraphSnapshotRequest({ researchId: 'r1' }, null), null);
  assert.equal(buildLanggraphSnapshotRequest({ researchId: 'r1' }, [1, 2]), null);
});

test('submitLanggraphSnapshot posts the snapshot body and treats backend failures as non-fatal', async () => {
  const requests: Array<{ url: string; init?: RequestInit }> = [];
  const okFetch = async (url: string, init?: RequestInit) => {
    requests.push({ url, init });
    return { ok: true, json: async () => ({ success: true, saved: true }) };
  };
  const snapshot = { version: 1, evidence: [{ citation_id: 1 }] };
  const saved = await submitLanggraphSnapshot(
    'http://127.0.0.1:8100',
    { researchId: 'research-2', sessionId: 'session-1', parentResearchId: 'research-1' },
    snapshot,
    okFetch
  );
  assert.equal(saved, true);
  assert.equal(requests[0].url, 'http://127.0.0.1:8100/api/task-memory/snapshot');
  assert.equal(requests[0].init?.method, 'POST');
  assert.deepEqual(JSON.parse(String(requests[0].init?.body)), {
    research_id: 'research-2',
    session_id: 'session-1',
    parent_research_id: 'research-1',
    snapshot,
  });

  const falseFetch = async () => ({
    ok: true,
    json: async () => ({ success: false, saved: false }),
  });
  assert.equal(
    await submitLanggraphSnapshot(
      'http://127.0.0.1:8100',
      { researchId: 'research-2' },
      snapshot,
      falseFetch
    ),
    false
  );
  const errorFetch = async () => {
    throw new Error('network');
  };
  assert.equal(
    await submitLanggraphSnapshot(
      'http://127.0.0.1:8100',
      { researchId: 'research-2' },
      snapshot,
      errorFetch
    ),
    false
  );
  assert.equal(
    await submitLanggraphSnapshot('', { researchId: 'research-2' }, snapshot, okFetch),
    false
  );
});
