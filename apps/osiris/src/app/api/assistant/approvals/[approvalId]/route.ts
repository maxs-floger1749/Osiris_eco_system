import { NextResponse } from 'next/server';
import { getOsirisRuntime } from '../../../../../lib/assistant-runtime';
import { isAssistantApiAuthorized } from '../../../../../lib/assistant-api-auth';

const OWNER_DEVICE_ID = 'authenticated-owner-client';
const MAX_BODY_BYTES = 8 * 1024;

export async function POST(
  req: Request,
  context: { params: Promise<{ approvalId: string }> },
) {
  if (!isAssistantApiAuthorized(req)) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  }

  const { approvalId } = await context.params;
  if (!/^[a-zA-Z0-9_-]{1,128}$/.test(approvalId)) {
    return NextResponse.json({ error: 'Invalid approval ID' }, { status: 400 });
  }

  const declaredLength = Number(req.headers.get('content-length') || 0);
  if (declaredLength > MAX_BODY_BYTES) {
    return NextResponse.json({ error: 'Payload too large' }, { status: 413 });
  }

  let body: unknown;
  try {
    if (!req.body) {
      return NextResponse.json({ error: 'Invalid JSON' }, { status: 400 });
    }
    const reader = req.body.getReader();
    const chunks: Uint8Array[] = [];
    let total = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        total += value.byteLength;
        if (total > MAX_BODY_BYTES) {
          await reader.cancel();
          return NextResponse.json({ error: 'Payload too large' }, { status: 413 });
        }
        chunks.push(value);
      }
    } finally {
      reader.releaseLock();
    }
    const bytes = new Uint8Array(total);
    let offset = 0;
    for (const chunk of chunks) {
      bytes.set(chunk, offset);
      offset += chunk.byteLength;
    }
    body = JSON.parse(new TextDecoder().decode(bytes)) as unknown;
  } catch {
    return NextResponse.json({ error: 'Invalid JSON' }, { status: 400 });
  }
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    return NextResponse.json({ error: 'Invalid request body' }, { status: 400 });
  }

  const decision = (body as Record<string, unknown>).decision;
  if (decision !== 'approved' && decision !== 'rejected') {
    return NextResponse.json({ error: 'Invalid decision' }, { status: 400 });
  }

  try {
    const rt = getOsirisRuntime();
    const task = await rt.orchestrator.resolveApproval(approvalId, decision, OWNER_DEVICE_ID);
    return NextResponse.json({ task });
  } catch (err) {
    const message = err instanceof Error ? err.message : 'Failed to resolve approval';
    const status = /expired/i.test(message)
      ? 410
      : /already resolved|no longer pending|does not match/i.test(message)
        ? 409
        : /not found/i.test(message)
          ? 404
          : 500;
    return NextResponse.json(
      { error: status === 500 ? 'Failed to resolve approval' : message },
      { status },
    );
  }
}
