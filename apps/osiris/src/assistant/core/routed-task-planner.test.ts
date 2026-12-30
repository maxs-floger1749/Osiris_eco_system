import { afterEach, describe, expect, it, vi } from 'vitest';
import { OllamaTaskPlanner, RoutedTaskPlanner } from './routed-task-planner';
import type { TaskPlanner } from './orchestrator';
import type { AssistantTask } from './task-types';
import { ToolRegistry } from './tool-registry';

const task = {
  prompt: 'Найди заметки о проекте',
  budget: { maxSteps: 10, maxToolCallsPerStep: 4, maxTotalTokens: 120_000, timeoutMs: 180_000, maxExternalRequests: 25 },
} as AssistantTask;

function planner(result: string): TaskPlanner {
  return { async plan() { return [{ title: result, toolName: 'memory.search', input: {} }]; } };
}

afterEach(() => vi.unstubAllGlobals());

describe('RoutedTaskPlanner', () => {
  it('uses the local planner in local mode even when cloud is configured', async () => {
    const local = planner('local');
    const cloud = planner('cloud');
    const routed = new RoutedTaskPlanner('local', local, cloud);
    await expect(routed.plan(task)).resolves.toMatchObject([{ title: 'local' }]);
  });

  it('uses cloud only after local failure in cooperative mode', async () => {
    const local: TaskPlanner = { async plan() { throw new Error('offline'); } };
    const cloud = planner('cloud fallback');
    const routed = new RoutedTaskPlanner('coop', local, cloud);
    await expect(routed.plan(task)).resolves.toMatchObject([{ title: 'cloud fallback' }]);
  });

  it('does not silently fall back in local mode', async () => {
    const local: TaskPlanner = { async plan() { throw new Error('offline'); } };
    const cloud = planner('must not run');
    const routed = new RoutedTaskPlanner('ollama', local, cloud);
    await expect(routed.plan(task)).rejects.toThrow('offline');
  });

  it('requires an explicitly configured cloud planner in api mode', async () => {
    const routed = new RoutedTaskPlanner('api', planner('local'));
    await expect(routed.plan(task)).rejects.toThrow('requires a configured cloud planner');
  });
});

describe('OllamaTaskPlanner', () => {
  it('accepts only registered tools and structured input', async () => {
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
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      message: { content: JSON.stringify([{ title: 'Search notes', toolName: 'memory.search', input: { text: 'project' } }]) },
    }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);

    const routed = new OllamaTaskPlanner(registry, { baseUrl: 'http://127.0.0.1:11434///', model: 'test-model' });
    await expect(routed.plan(task)).resolves.toMatchObject({
      actions: [{ title: 'Search notes', toolName: 'memory.search', input: { text: 'project' } }],
      provider: 'ollama',
    });
    expect(fetchMock).toHaveBeenCalledWith('http://127.0.0.1:11434/api/chat', expect.objectContaining({
      method: 'POST',
    }));
  });


  it('returns normalized Ollama usage metadata with the plan', async () => {
    const registry = new ToolRegistry();
    registry.register({
      name: 'memory.search', domain: 'memory', description: 'Search',
      riskLevel: 'read', requiredScopes: [], timeoutMs: 1000,
      async execute() { return { ok: true, untrustedExternalData: false, data: [] }; },
    });
    const response = {
      message: { content: JSON.stringify([{ title: 'Search', toolName: 'memory.search', input: {} }]) },
      prompt_eval_count: 21,
      eval_count: 7,
    };
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(response), { status: 200 })));
    const local = new OllamaTaskPlanner(registry);
    await expect(local.plan(task)).resolves.toMatchObject({
      usage: { promptTokens: 21, completionTokens: 7, totalTokens: 28 },
      provider: 'ollama',
    });
  });

  it('forwards parent cancellation to the Ollama request', async () => {
    const registry = new ToolRegistry();
    const controller = new AbortController();
    controller.abort();
    const fetchMock = vi.fn((_url: string, init?: RequestInit) => {
      expect(init?.signal?.aborted).toBe(true);
      return Promise.reject(new Error('aborted'));
    });
    vi.stubGlobal('fetch', fetchMock);
    const local = new OllamaTaskPlanner(registry);
    await expect(local.plan(task, controller.signal)).rejects.toThrow('aborted');
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it('rejects unknown tool names from model output', async () => {
    const registry = new ToolRegistry();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
      message: { content: JSON.stringify([{ title: 'Unsafe', toolName: 'shell.exec', input: {} }]) },
    }), { status: 200 })));
    const local = new OllamaTaskPlanner(registry);
    await expect(local.plan(task)).rejects.toThrow('unavailable tool: shell.exec');
  });
});
