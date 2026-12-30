import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  submitTask: vi.fn(),
  runTask: vi.fn(),
  authorized: vi.fn(),
}));

vi.mock('../../../../lib/assistant-runtime', () => ({
  getOsirisRuntime: () => ({ mode: 'test', orchestrator: { submitTask: mocks.submitTask, runTask: mocks.runTask } }),
}));
vi.mock('../../../../lib/assistant-api-auth', () => ({
  isAssistantApiAuthorized: mocks.authorized,
}));

import { POST } from './route';

beforeEach(() => {
  mocks.authorized.mockReturnValue(true);
  mocks.submitTask.mockResolvedValue({ taskId: 'task-1', status: 'queued' });
  mocks.runTask.mockResolvedValue(undefined);
});
afterEach(() => vi.clearAllMocks());

describe('assistant task API', () => {
  it('rejects unauthenticated callers before reading the body', async () => {
    mocks.authorized.mockReturnValue(false);
    const response = await POST(new Request('http://localhost/api/assistant/tasks', { method: 'POST', body: '{' }));
    expect(response.status).toBe(401);
    expect(mocks.submitTask).not.toHaveBeenCalled();
  });

  it('rejects malformed JSON and invalid UTF-8', async () => {
    const malformed = await POST(new Request('http://localhost/api/assistant/tasks', { method: 'POST', body: '{' }));
    expect(malformed.status).toBe(400);

    const invalidUtf8 = new ReadableStream<Uint8Array>({
      start(controller) { controller.enqueue(new Uint8Array([0xc3, 0x28])); controller.close(); },
    });
    const invalid = await POST(new Request('http://localhost/api/assistant/tasks', {
      method: 'POST', body: invalidUtf8, duplex: 'half',
    } as RequestInit));
    expect(invalid.status).toBe(400);
    expect(mocks.submitTask).not.toHaveBeenCalled();
  });

  it.each(['null', '[]', '42', '"prompt"'])('rejects non-object JSON payload %s', async (body) => {
    const response = await POST(new Request('http://localhost/api/assistant/tasks', { method: 'POST', body }));
    expect(response.status).toBe(400);
    expect(mocks.submitTask).not.toHaveBeenCalled();
  });

  it('rejects an oversized streamed body without content-length', async () => {
    const body = new ReadableStream<Uint8Array>({
      start(controller) { controller.enqueue(new Uint8Array(33 * 1024)); controller.close(); },
    });
    const response = await POST(new Request('http://localhost/api/assistant/tasks', {
      method: 'POST', body, duplex: 'half',
    } as RequestInit));
    expect(response.status).toBe(413);
    expect(mocks.submitTask).not.toHaveBeenCalled();
  });

  it('submits a valid task with server-controlled identity and least privilege scopes', async () => {
    const response = await POST(new Request('http://localhost/api/assistant/tasks', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ prompt: '  inspect this code  ', platform: 'desktop', inputMode: 'voice', grantedScopes: ['admin'] }),
    }));
    expect(response.status).toBe(202);
    expect(mocks.submitTask).toHaveBeenCalledWith({
      userId: 'owner', originDeviceId: 'authenticated-owner-client',
      originPlatform: 'desktop', inputMode: 'voice', prompt: 'inspect this code',
      grantedScopes: ['memory:read'],
    });
    expect(mocks.runTask).toHaveBeenCalledWith('task-1');
  });
});
