import { afterEach, describe, expect, it, vi } from 'vitest';
import { stealthFetch, stealthHeaders } from './stealthFetch';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('OSIRIS upstream fetch identity', () => {
  it('does not forge client or proxy identity headers', () => {
    const headers = stealthHeaders();
    expect(headers['X-Forwarded-For']).toBeUndefined();
    expect(headers['X-Real-IP']).toBeUndefined();
    expect(headers['user-agent']).toContain('OSIRIS');
  });

  it('preserves caller headers without replacing network identity', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      expect(headers.get('X-Forwarded-For')).toBeNull();
      expect(headers.get('X-Real-IP')).toBeNull();
      expect(headers.get('Accept')).toBe('application/json');
      return Response.json({ ok: true });
    });
    vi.stubGlobal('fetch', fetchMock);

    const response = await stealthFetch('https://example.com/data', {
      headers: { Accept: 'application/json' },
    });

    expect(response.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledOnce();
  });
});
