import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  resolveApproval: vi.fn(),
  authorized: vi.fn(),
}));

vi.mock('../../../../../lib/assistant-runtime', () => ({
  getOsirisRuntime: () => ({ orchestrator: { resolveApproval: mocks.resolveApproval } }),
}));
vi.mock('../../../../../lib/assistant-api-auth', () => ({
  isAssistantApiAuthorized: mocks.authorized,
}));

import { POST } from './route';

const context = { params: Promise.resolve({ approvalId: 'approval_123' }) };

beforeEach(() => {
  mocks.authorized.mockReturnValue(true);
  mocks.resolveApproval.mockResolvedValue({ taskId: 'task-1', status: 'completed' });
});
afterEach(() => vi.clearAllMocks());

describe('assistant approval API', () => {
  it('rejects unauthenticated callers before reading the body', async () => {
    mocks.authorized.mockReturnValue(false);
    const response = await POST(new Request('http://localhost/api/assistant/approvals/approval_123', {
      method: 'POST',
      body: '{',
    }), context);
    expect(response.status).toBe(401);
    expect(mocks.resolveApproval).not.toHaveBeenCalled();
  });

  it('rejects malformed JSON', async () => {
    const response = await POST(new Request('http://localhost/api/assistant/approvals/approval_123', {
      method: 'POST',
      body: '{',
    }), context);
    expect(response.status).toBe(400);
    expect(mocks.resolveApproval).not.toHaveBeenCalled();
  });

  it('rejects an oversized streamed body even without content-length', async () => {
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new Uint8Array(9 * 1024));
        controller.close();
      },
    });
    const response = await POST(new Request('http://localhost/api/assistant/approvals/approval_123', {
      method: 'POST',
      body,
      // Required by Node's Request implementation for a streaming request.
      duplex: 'half',
    } as RequestInit), context);
    expect(response.status).toBe(413);
    expect(mocks.resolveApproval).not.toHaveBeenCalled();
  });

  it('rejects invalid decisions without invoking the orchestrator', async () => {
    const response = await POST(new Request('http://localhost/api/assistant/approvals/approval_123', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ decision: 'maybe' }),
    }), context);
    expect(response.status).toBe(400);
    expect(mocks.resolveApproval).not.toHaveBeenCalled();
  });

  it('returns 410 when an approval has expired', async () => {
    mocks.resolveApproval.mockRejectedValue(new Error('Approval has expired'));
    const response = await POST(new Request('http://localhost/api/assistant/approvals/approval_123', {
      method: 'POST',
      body: JSON.stringify({ decision: 'approved' }),
    }), context);
    expect(response.status).toBe(410);
  });

  it('returns 409 when an approval was already resolved', async () => {
    mocks.resolveApproval.mockRejectedValue(new Error('Approval already resolved: approved'));
    const response = await POST(new Request('http://localhost/api/assistant/approvals/approval_123', {
      method: 'POST',
      body: JSON.stringify({ decision: 'rejected' }),
    }), context);
    expect(response.status).toBe(409);
  });

  it('passes a valid decision to the orchestrator', async () => {
    const response = await POST(new Request('http://localhost/api/assistant/approvals/approval_123', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ decision: 'approved' }),
    }), context);
    expect(response.status).toBe(200);
    expect(mocks.resolveApproval).toHaveBeenCalledWith(
      'approval_123',
      'approved',
      'authenticated-owner-client',
    );
  });
});
