import { NextResponse } from 'next/server';
import { getOsirisRuntime } from '../../../../lib/assistant-runtime';
import { isAssistantApiAuthorized } from '../../../../lib/assistant-api-auth';

const MAX_BODY_BYTES = 32 * 1024;
const OWNER_USER_ID = process.env.OSIRIS_OWNER_USER_ID?.trim() || 'owner';
const OWNER_DEVICE_ID = 'authenticated-owner-client';

function unauthorized() {
  return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
}

async function readBoundedBody(req: Request): Promise<string | null> {
  const declaredLength = Number(req.headers.get('content-length') || 0);
  if (declaredLength > MAX_BODY_BYTES) return null;
  if (!req.body) return '';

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
        return null;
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
  return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
}

export async function GET(req: Request) {
  if (!isAssistantApiAuthorized(req)) return unauthorized();

  const { searchParams } = new URL(req.url);
  const taskId = searchParams.get('taskId');
  const rt = getOsirisRuntime();

  if (taskId) {
    if (!/^[a-zA-Z0-9_-]{1,128}$/.test(taskId)) {
      return NextResponse.json({ error: 'Invalid task ID' }, { status: 400 });
    }
    const task = await rt.taskStore.get(taskId);
    if (!task || task.userId !== OWNER_USER_ID) {
      return NextResponse.json({ error: 'Task not found' }, { status: 404 });
    }
    return NextResponse.json({ mode: rt.mode, task });
  }

  const tasks = rt.taskStore.list ? await rt.taskStore.list() : [];
  return NextResponse.json({
    mode: rt.mode,
    tasks: tasks.filter((task) => task.userId === OWNER_USER_ID).slice(0, 100),
  });
}

export async function POST(req: Request) {
  if (!isAssistantApiAuthorized(req)) return unauthorized();

  let raw: string | null;
  try {
    raw = await readBoundedBody(req);
  } catch {
    return NextResponse.json({ error: 'Could not read request body' }, { status: 400 });
  }
  if (raw === null) {
    return NextResponse.json({ error: 'Payload too large' }, { status: 413 });
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw) as unknown;
  } catch {
    return NextResponse.json({ error: 'Invalid JSON' }, { status: 400 });
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return NextResponse.json({ error: 'Invalid request body' }, { status: 400 });
  }
  const body = parsed as Record<string, unknown>;

  const prompt = typeof body.prompt === 'string' ? body.prompt.trim() : '';
  const platform = body.platform === 'android' || body.platform === 'desktop' ? body.platform : 'web';
  const inputMode = body.inputMode === 'voice' ? 'voice' : 'text';

  if (!prompt || prompt.length > 4000) {
    return NextResponse.json({ error: 'Invalid prompt' }, { status: 400 });
  }

  const rt = getOsirisRuntime();
  const task = await rt.orchestrator.submitTask({
    userId: OWNER_USER_ID,
    originDeviceId: OWNER_DEVICE_ID,
    originPlatform: platform,
    inputMode,
    prompt,
    // Least privilege: read-only memory access. Additional scopes must be
    // introduced by a reviewed, per-tool approval flow, never by client input.
    grantedScopes: ['memory:read'],
  });

  void rt.orchestrator.runTask(task.taskId).catch((error: unknown) => {
    console.error('[OSIRIS] Background task failed:', error instanceof Error ? error.message : 'unknown error');
  });
  return NextResponse.json({ mode: rt.mode, task }, { status: 202 });
}
