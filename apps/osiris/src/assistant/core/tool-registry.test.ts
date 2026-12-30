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
});
