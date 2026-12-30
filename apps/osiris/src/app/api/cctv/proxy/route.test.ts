import { describe, expect, it } from 'vitest';
import { GET } from './route';

describe('camera proxy policy', () => {
  it('refuses to proxy upstream frames or bypass provider embedding restrictions', async () => {
    const response = await GET();
    expect(response.status).toBe(410);
    await expect(response.json()).resolves.toMatchObject({ error: expect.stringContaining('disabled') });
  });
});
