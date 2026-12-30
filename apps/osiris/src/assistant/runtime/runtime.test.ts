import { InMemoryTaskStore } from '../../lib/assistant-runtime';
import { describe, expect, it } from 'vitest';
import { parseRssJobs } from '../automation/rss-freelance-adapter';
import { PostgresTaskStore, type PgQueryable } from '../storage/pg-store';

describe('InMemoryTaskStore', () => {
  it('rejects stale and duplicate task versions while accepting newer versions', async () => {
    const store = new InMemoryTaskStore();
    const task = {
      taskId: 'memory-cas-task',
      userId: 'u-1',
      originDeviceId: 'd-1',
      originPlatform: 'web' as const,
      inputMode: 'text' as const,
      prompt: 'CAS',
      status: 'queued' as const,
      budget: { maxSteps: 2, maxToolCallsPerStep: 1, maxTotalTokens: 1000, timeoutMs: 10000, maxExternalRequests: 2 },
      grantedScopes: [],
      steps: [],
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
      version: 1,
    };
    await store.save(task);
    await expect(store.save({ ...task })).rejects.toThrow(/stale task version/);
    await expect(store.save({ ...task, version: 0 })).rejects.toThrow(/stale task version/);
    await store.save({ ...task, version: 2, status: 'running' });
    expect((await store.get(task.taskId))?.version).toBe(2);
    expect((await store.get(task.taskId))?.status).toBe('running');
  });
});

describe('parseRssJobs', () => {
  it('parses valid HTTPS RSS items and strips HTML', () => {
    const xml = `
      <rss><channel>
        <item>
          <title>TypeScript API Audit</title>
          <description><![CDATA[<p>Нужен аудит Next.js маршрутов</p>]]></description>
          <link>https://example.com/jobs/42</link>
          <pubDate>Tue, 15 Dec 2026 12:00:00 GMT</pubDate>
        </item>
      </channel></rss>
    `;
    const jobs = parseRssJobs(xml, 'TestFeed', ['typescript']);
    expect(jobs).toHaveLength(1);
    expect(jobs[0].title).toBe('TypeScript API Audit');
    expect(jobs[0].description).toContain('Нужен аудит Next.js маршрутов');
  });
});

describe('PostgresTaskStore', () => {
  it('resolves an approval with a single conditional SQL update', async () => {
    let capturedSql = '';
    let capturedParams: unknown[] | undefined;
    const mockDb: PgQueryable = {
      async query<T = Record<string, unknown>>(sql: string, params?: unknown[]) {
        capturedSql = sql;
        capturedParams = params;
        return { rows: [{ status: 'approved' } as T] };
      },
    };
    const store = new PostgresTaskStore(mockDb);
    const status = await store.resolveApprovalAtomic(
      'approval-1',
      'approved',
      'device-owner',
      '2026-12-30T12:00:00.000Z',
    );

    expect(status).toBe('approved');
    expect(capturedSql).toContain("status = 'pending'");
    expect(capturedSql).toContain('expires_at IS NULL');
    expect(capturedSql).toContain('RETURNING status');
    expect(capturedParams).toEqual([
      'approval-1',
      'approved',
      'device-owner',
      '2026-12-30T12:00:00.000Z',
    ]);
  });

  it('executes parameterized SQL on save', async () => {
    const calls: Array<{ sql: string; params?: unknown[] }> = [];
    const mockDb: PgQueryable = {
      async query<T = Record<string, unknown>>(sql: string, params?: unknown[]) {
        calls.push({ sql, params });
        return { rows: [{ task_id: 't-1' } as T] };
      },
    };
    const store = new PostgresTaskStore(mockDb);
    await store.save({
      taskId: 't-1',
      userId: 'u-1',
      originDeviceId: 'd-1',
      originPlatform: 'android',
      inputMode: 'voice',
      prompt: 'Тест',
      status: 'queued',
      budget: { maxSteps: 5, maxToolCallsPerStep: 2, maxTotalTokens: 10000, timeoutMs: 30000, maxExternalRequests: 5 },
      grantedScopes: [],
      steps: [{ stepId: 's-1', order: 1, title: 'step', toolName: 'memory.search', status: 'pending', actionInput: { text: 'safe' } }],
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
      version: 1,
      llmUsage: { promptTokens: 12, completionTokens: 8, totalTokens: 20 },
      llmProvider: 'gemini',
      externalRequestsUsed: 3,
    });
    expect(calls).toHaveLength(1);
    expect(calls[0].sql).toContain('INSERT INTO assistant_tasks');
    expect(calls[0].sql).toContain('WHERE assistant_tasks.version < EXCLUDED.version');
    expect(calls[0].sql).toContain('budget = EXCLUDED.budget');
    expect(calls[0].sql).toContain('SELECT task_id FROM saved_task');
    expect(calls[0].sql).toContain('jsonb_to_recordset');
    expect(JSON.parse(String(calls[0].params?.[8]))).toMatchObject({
      maxTotalTokens: 10000,
      _osirisLlmUsage: { promptTokens: 12, completionTokens: 8, totalTokens: 20 },
      _osirisLlmProvider: 'gemini',
      _osirisExternalRequestsUsed: 3,
    });
    expect(JSON.parse(String(calls[0].params?.[15]))).toEqual([{
      step_id: 's-1', step_order: 1, title: 'step', tool_name: 'memory.search',
      status: 'pending', started_at: null, finished_at: null, error: null, action_input: { text: 'safe' },
    }]);
  });

  it('decodes planner usage defensively without leaking internal budget keys', async () => {
    let queryIndex = 0;
    const mockDb: PgQueryable = {
      async query<T = Record<string, unknown>>() {
        queryIndex += 1;
        if (queryIndex === 1) {
          return { rows: [{
            task_id: 'usage-read-task',
            project_id: null,
            user_id: 'u-1',
            origin_device_id: 'd-1',
            origin_platform: 'web',
            input_mode: 'text',
            prompt: 'usage read',
            status: 'completed',
            budget: JSON.stringify({
              maxSteps: 4,
              _osirisLlmUsage: { promptTokens: 7, completionTokens: 5, totalTokens: 12 },
              _osirisLlmProvider: 'ollama',
              _osirisExternalRequestsUsed: 2,
            }),
            granted_scopes: [],
            result_summary: null,
            artifact_urls: [],
            created_at: '2026-12-30T12:00:00.000Z',
            updated_at: '2026-12-30T12:01:00.000Z',
            version: 2,
          } as T] };
        }
        return { rows: [] as T[] };
      },
    };
    const task = await new PostgresTaskStore(mockDb).get('usage-read-task');

    expect(task?.budget).toEqual({ maxSteps: 4, maxToolCallsPerStep: 4, maxTotalTokens: 120_000, timeoutMs: 180_000, maxExternalRequests: 25 });
    expect(task?.llmUsage).toEqual({ promptTokens: 7, completionTokens: 5, totalTokens: 12 });
    expect(task?.llmProvider).toBe('ollama');
    expect(task?.externalRequestsUsed).toBe(2);
  });

  it('ignores malformed persisted usage metadata', async () => {
    let queryIndex = 0;
    const mockDb: PgQueryable = {
      async query<T = Record<string, unknown>>() {
        queryIndex += 1;
        if (queryIndex === 1) {
          return { rows: [{
            task_id: 'bad-usage-task',
            user_id: 'u-1',
            origin_device_id: 'd-1',
            origin_platform: 'web',
            input_mode: 'text',
            prompt: 'bad usage',
            status: 'completed',
            budget: {
              maxSteps: 3,
              _osirisLlmUsage: { promptTokens: -1, completionTokens: Number.MAX_SAFE_INTEGER + 1 },
              _osirisLlmProvider: '   ',
            },
            granted_scopes: [],
            artifact_urls: [],
            created_at: '2026-12-30T12:00:00.000Z',
            updated_at: '2026-12-30T12:01:00.000Z',
            version: 1,
          } as T] };
        }
        return { rows: [] as T[] };
      },
    };
    const task = await new PostgresTaskStore(mockDb).get('bad-usage-task');

    expect(task?.budget).toEqual({ maxSteps: 3, maxToolCallsPerStep: 4, maxTotalTokens: 120_000, timeoutMs: 180_000, maxExternalRequests: 25 });
    expect(task?.llmUsage).toBeUndefined();
    expect(task?.llmProvider).toBeUndefined();
  });

  it('rejects stale task versions instead of overwriting newer persisted state', async () => {
    const mockDb: PgQueryable = {
      async query<T = Record<string, unknown>>() {
        return { rows: [] as T[] };
      },
    };
    const store = new PostgresTaskStore(mockDb);
    await expect(store.save({
      taskId: 'stale-task',
      userId: 'u-1',
      originDeviceId: 'd-1',
      originPlatform: 'web',
      inputMode: 'text',
      prompt: 'stale update',
      status: 'running',
      budget: { maxSteps: 2, maxToolCallsPerStep: 1, maxTotalTokens: 1000, timeoutMs: 10000, maxExternalRequests: 2 },
      grantedScopes: [],
      steps: [],
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
      version: 2,
    })).rejects.toThrow(/stale task version/);
  });
});
