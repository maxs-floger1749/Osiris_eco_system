import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  getClientIp,
  isPublicIp,
  isRateLimited,
  parseIPv4,
  safeFetch,
  validateHost,
} from './ssrf-guard';

describe('SSRF address validation', () => {
  it('accepts only canonical dotted-quad IPv4 literals', () => {
    expect(parseIPv4('8.8.8.8')).toBe('8.8.8.8');
    expect(parseIPv4('256.1.1.1')).toBeNull();
    expect(parseIPv4('2130706433')).toBeNull();
    expect(parseIPv4('0177.0.0.1')).toBeNull();
    expect(parseIPv4('0x7f.0.0.1')).toBeNull();
  });

  it('rejects ambiguous numeric IPv4 spellings before DNS resolution', async () => {
    await expect(validateHost('0177.0.0.1')).resolves.toMatchObject({ ok: false });
    await expect(validateHost('2130706433')).resolves.toMatchObject({ ok: false });
    await expect(validateHost('0x7f.0.0.1')).resolves.toMatchObject({ ok: false });
  });

  it('rejects private, loopback and link-local IPv4 destinations', async () => {
    for (const address of ['10.0.0.1', '172.16.0.1', '192.168.1.1', '127.0.0.1', '169.254.169.254']) {
      await expect(validateHost(address)).resolves.toMatchObject({ ok: false });
    }
  });

  it('rejects reserved IPv6 literals and permits a public IPv6 literal', async () => {
    await expect(validateHost('::1')).resolves.toMatchObject({ ok: false });
    await expect(validateHost('fe80::1')).resolves.toMatchObject({ ok: false });
    await expect(validateHost('2001:4860:4860::8888')).resolves.toMatchObject({ ok: true });
  });

  it('distinguishes the private 172.16/12 block from public 172/8 addresses', () => {
    expect(isPublicIp('172.16.0.1')).toBe(false);
    expect(isPublicIp('172.56.0.1')).toBe(true);
    expect(isPublicIp('8.8.8.8')).toBe(true);
    expect(isPublicIp('192.168.1.2')).toBe(false);
  });

  it('rejects localhost and unsupported URL protocols before fetching', async () => {
    await expect(validateHost('localhost')).resolves.toMatchObject({ ok: false });
    await expect(safeFetch('file:///etc/passwd')).rejects.toThrow(/blocked protocol/);
  });
});

describe('proxy identity and local rate limiter', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('uses the nearest forwarded peer rather than the client-controlled first entry', () => {
    const request = new Request('https://osiris.example/api', {
      headers: { 'x-forwarded-for': '203.0.113.99, 198.51.100.8, 8.8.8.8' },
    });
    expect(getClientIp(request)).toBe('8.8.8.8');
  });

  it('limits requests within a fixed window and resets after expiry', () => {
    vi.useFakeTimers();
    const ip = '192.0.2.200';
    expect(isRateLimited(ip, 2, 1_000)).toBe(false);
    expect(isRateLimited(ip, 2, 1_000)).toBe(false);
    expect(isRateLimited(ip, 2, 1_000)).toBe(true);
    vi.advanceTimersByTime(1_001);
    expect(isRateLimited(ip, 2, 1_000)).toBe(false);
  });
});
