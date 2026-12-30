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

  let body: Record<string, unknown>;
  try {
    const raw = await req.text();
    if (Buffer.byteLength(raw, 'utf8') > MAX_BODY_BYTES) {
      return NextResponse.json({ error: 'Payload too large' }, { status: 413 });
    }
    body = JSON.parse(raw) as Record<string, unknown>;
  } catch {
    return NextResponse.json({ error: 'Invalid JSON' }, { status: 400 });
  }

  const decision = body.decision;
  if (decision !== 'approved' && decision !== 'rejected') {
    return NextResponse.json({ error: 'Invalid decision' }, { status: 400 });
  }

  try {
    const rt = getOsirisRuntime();
    const task = await rt.orchestrator.resolveApproval(approvalId, decision, OWNER_DEVICE_ID);
    return NextResponse.json({ task });
  } catch (err) {
    return NextResponse.json(
      { error: err instanceof Error ? err.message : 'Failed to resolve approval' },
      { status: 404 },
    );
  }
}
