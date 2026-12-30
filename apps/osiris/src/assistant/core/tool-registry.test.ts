import { describe, expect, it } from 'vitest';
import { ToolRegistry } from './tool-registry';
import type { ToolContext } from '../tools/tool-contract';

function context(signal = new AbortController().signal): ToolContext {
  return {
    taskId: 'task-1',
    userId: 'user-1',
    deviceId: 'device-1',
    abortSignal: signal,
    grantedScopes: ['notes:write'],
    externalRequestBudget: {
      used: 0,
      remaining: 5,
      tryConsume: () => true,
    },
  };
}

describe('ToolRegistry', () => {
  it('rejects tools with invalid timeout configuration', () => {
    const registry = new ToolRegistry();
    expect(() => registry.register({
      name: 'invalid',
      domain: 'test',
      description: 'invalid timeout',
      riskLevel: 'read',
      requiredScopes: [],
      timeoutMs: 0,
      async execute() { return { ok: true, untrustedExternalData: false, data: null }; },
    })).toThrow(/positive finite number/);
  });

  it('returns a hard timeout even when a tool ignores AbortSignal', async () => {
    const registry = new ToolRegistry();
    registry.register({
      name: 'slow.tool',
      domain: 'test',
      description: 'never resolves',
      riskLevel: 'read',
      requiredScopes: [],
      timeoutMs: 15,
      async execute() {
        return new Promise(() => undefined);
      },
    });

    const result = await registry.executeWithTimeout('slow.tool', {}, context());
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.errorCode).toBe('TOOL_TIMEOUT');
  });

  it('stops waiting when the parent task is cancelled', async () => {
    const registry = new ToolRegistry();
    registry.register({
      name: 'slow.tool',
      domain: 'test',
      description: 'never resolves',
      riskLevel: 'read',
      requiredScopes: [],
      timeoutMs: 5000,
      async execute() {
        return new Promise(() => undefined);
      },
    });
    const parent = new AbortController();
    const pending = registry.executeWithTimeout('slow.tool', {}, context(parent.signal));
    parent.abort();

    const result = await pending;
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.errorCode).toBe('TOOL_ABORTED');
  });

  it('checks required scopes before executing a tool', async () => {
    const registry = new ToolRegistry();
    let called = false;
    registry.register({
      name: 'notes.write',
      domain: 'notes',
      description: 'write note',
      riskLevel: 'write',
      requiredScopes: ['notes:write', 'project:write'],
      timeoutMs: 100,
      async execute() {
        called = true;
        return { ok: true, untrustedExternalData: false, data: null };
      },
    });

    const result = await registry.executeWithTimeout('notes.write', {}, context());
    expect(result.ok).toBe(false);
    expect(called).toBe(false);
    if (!result.ok) expect(result.errorCode).toBe('INSUFFICIENT_SCOPE');
  });
  it('lets a tool consume one shared reservation per outbound request', async () => {
    const registry = new ToolRegistry();
    let used = 0;
    let observedUsed = -1;
    registry.register({
      name: 'network.tool', domain: 'network', description: 'metered request test',
      riskLevel: 'read', requiredScopes: [], timeoutMs: 100,
      async execute(_input, ctx) {
        expect(ctx.externalRequestBudget.tryConsume()).toBe(true);
        expect(ctx.externalRequestBudget.tryConsume()).toBe(true);
        observedUsed = ctx.externalRequestBudget.used;
        return { ok: true, untrustedExternalData: false, data: null };
      },
    });
    const result = await registry.executeWithTimeout('network.tool', {}, {
      ...context(),
      externalRequestBudget: {
        tryConsume() { if (used >= 2) return false; used += 1; return true; },
        get used() { return used; },
        get remaining() { return 2 - used; },
      },
    });
    expect(result.ok).toBe(true);
    expect(observedUsed).toBe(2);
  });

  it('can reject an outbound request before it starts when the budget is exhausted', async () => {
    const registry = new ToolRegistry();
    let requestStarted = false;
    registry.register({
      name: 'network.tool', domain: 'network', description: 'exhausted budget test',
      riskLevel: 'read', requiredScopes: [], timeoutMs: 100,
      async execute(_input, ctx) {
        if (!ctx.externalRequestBudget.tryConsume()) {
          return { ok: false, untrustedExternalData: false, errorCode: 'EXTERNAL_REQUEST_BUDGET_EXCEEDED', errorMessage: 'Request budget exhausted' };
        }
        requestStarted = true;
        return { ok: true, untrustedExternalData: false, data: null };
      },
    });
    const result = await registry.executeWithTimeout('network.tool', {}, {
      ...context(),
      externalRequestBudget: { used: 2, remaining: 0, tryConsume: () => false },
    });
    expect(result.ok).toBe(false);
    expect(requestStarted).toBe(false);
    if (!result.ok) expect(result.errorCode).toBe('EXTERNAL_REQUEST_BUDGET_EXCEEDED');
  });

});
