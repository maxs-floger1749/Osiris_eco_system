import { afterEach, describe, expect, it, vi } from 'vitest';
import { LlmTaskPlanner } from './llm-planner';
import { ToolRegistry } from './tool-registry';
import type { AssistantTask } from './task-types';

const task = {
  prompt: 'Search project notes',
  budget: { maxSteps: 2 },
} as AssistantTask;

function setup(modelOutput: unknown) {
  const registry = new ToolRegistry();
  registry.register({
    name: 'memory.search',
    domain: 'memory',
    description: 'Search memory',
    riskLevel: 'read',
    requiredScopes: ['memory:read'],
    timeoutMs: 1000,
    async execute() { return { ok: true, untrustedExternalData: false, data: [] }; },
  });
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
    candidates: [{ content: { parts: [{ text: JSON.stringify(modelOutput) }] } }],
  }), { status: 200 })));
  return new LlmTaskPlanner(registry, { apiKey: 'test-key' });
}

afterEach(() => vi.unstubAllGlobals());

describe('LlmTaskPlanner output validation', () => {
  it('accepts a valid plan using a registered tool', async () => {
    const planner = setup([{ title: 'Search notes', toolName: 'memory.search', input: { query: 'OSIRIS' } }]);
    await expect(planner.plan(task)).resolves.toMatchObject({
      actions: [{ title: 'Search notes', toolName: 'memory.search', input: { query: 'OSIRIS' } }],
      provider: 'gemini',
    });
  });

  it('returns normalized Gemini usage metadata with the plan', async () => {
    const planner = setup([{ title: 'Search', toolName: 'memory.search', input: {} }]);
    vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({
      candidates: [{ content: { parts: [{ text: JSON.stringify([{ title: 'Search', toolName: 'memory.search', input: {} }]) }] } }],
      usageMetadata: { promptTokenCount: 17, candidatesTokenCount: 9, totalTokenCount: 26 },
    }), { status: 200 }));
    await expect(planner.plan(task)).resolves.toMatchObject({
      usage: { promptTokens: 17, completionTokens: 9, totalTokens: 26 },
      provider: 'gemini',
    });
  });

  it('rejects unknown tools instead of silently forwarding a partial plan', async () => {
    const planner = setup([{ title: 'Run shell', toolName: 'shell.exec', input: {} }]);
    await expect(planner.plan(task)).rejects.toThrow('unavailable tool: shell.exec');
  });

  it('rejects malformed entries instead of silently dropping them', async () => {
    const planner = setup([{ title: 'Valid', toolName: 'memory.search' }, { title: 7, toolName: 'memory.search' }]);
    await expect(planner.plan(task)).rejects.toThrow('missing title or toolName');
  });


  it('passes the task cancellation signal to the Gemini request', async () => {
    const planner = setup([]);
    const controller = new AbortController();
    controller.abort();
    const fetchMock = vi.mocked(fetch);
    fetchMock.mockImplementation(async (_input, init) => {
      expect(init?.signal?.aborted).toBe(true);
      throw new Error('aborted');
    });
    await expect(planner.plan(task, controller.signal)).rejects.toThrow('aborted');
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it('rejects array input and plans above the task step budget', async () => {
    const malformed = setup([{ title: 'Bad input', toolName: 'memory.search', input: [] }]);
    await expect(malformed.plan(task)).rejects.toThrow('input for step 0 must be an object');

    const oversized = setup([
      { title: 'One', toolName: 'memory.search' },
      { title: 'Two', toolName: 'memory.search' },
      { title: 'Three', toolName: 'memory.search' },
    ]);
    await expect(oversized.plan(task)).rejects.toThrow('exceeded the task step budget');
  });
});
