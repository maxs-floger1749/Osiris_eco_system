import { createServer, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { afterEach, describe, expect, it } from 'vitest';
import { stealthFetch, stealthHeaders, STEALTH_UA } from './stealthFetch';

let server: Server | null = null;

async function serve(handler: Parameters<typeof createServer>[1]): Promise<string> {
  server = createServer(handler);
  await new Promise<void>(resolve => server!.listen(0, '127.0.0.1', resolve));
  const { port } = server!.address() as AddressInfo;
  return `http://127.0.0.1:${port}`;
}

afterEach(async () => {
  if (server) {
    await new Promise<void>(resolve => server!.close(() => resolve()));
    server = null;
  }
});

describe('stealthFetch', () => {
  it('identifies itself and asks for JSON on the wire', async () => {
    let seen: Record<string, string | string[] | undefined> = {};
    const base = await serve((req, res) => {
      seen = req.headers;
      res.setHeader('content-type', 'application/json');
      res.end('{"ok":true}');
    });

    const res = await stealthFetch(`${base}/cameras`);

    expect(res.ok).toBe(true);
    await expect(res.json()).resolves.toEqual({ ok: true });
    expect(seen['user-agent']).toBe(STEALTH_UA);
    expect(String(seen.accept)).toContain('application/json');
  });

  it('keeps a caller header and still sends the identifying ones', async () => {
    let seen: Record<string, string | string[] | undefined> = {};
    const base = await serve((req, res) => {
      seen = req.headers;
      res.end('{}');
    });

    await stealthFetch(`${base}/state`, { headers: { Authorization: 'Bearer token' } });

    expect(seen.authorization).toBe('Bearer token');
    expect(seen['user-agent']).toBe(STEALTH_UA);
  });

  it('lets a caller override the default User-Agent', async () => {
    let agent: string | undefined;
    const base = await serve((req, res) => {
      agent = req.headers['user-agent'] as string;
      res.end('{}');
    });

    await stealthFetch(`${base}/`, { headers: { 'User-Agent': 'custom/1.0' } });

    expect(agent).toBe('custom/1.0');
  });

  it('returns an error response instead of throwing, so the caller can report the region', async () => {
    const base = await serve((_req, res) => {
      res.statusCode = 503;
      res.end('down');
    });

    const res = await stealthFetch(`${base}/flaky`);

    expect(res.ok).toBe(false);
    expect(res.status).toBe(503);
    await expect(res.text()).resolves.toBe('down');
  });

  it('honours the caller signal', async () => {
    const base = await serve(() => {
      /* never answers */
    });

    await expect(
      stealthFetch(`${base}/slow`, { signal: AbortSignal.timeout(50) }),
    ).rejects.toThrow();
  });

  it('refuses a non-HTTP scheme before touching the network', async () => {
    await expect(stealthFetch('file:///etc/passwd')).rejects.toThrow(/refuses file:/);
  });

  it('exposes the same headers it sends', () => {
    const headers = stealthHeaders({ 'X-Extra': '1' });
    expect(headers['User-Agent']).toBe(STEALTH_UA);
    expect(headers['X-Extra']).toBe('1');
    expect(stealthHeaders()).not.toHaveProperty('X-Extra');
  });
});
