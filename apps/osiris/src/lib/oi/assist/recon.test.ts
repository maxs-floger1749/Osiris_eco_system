import { describe, expect, it } from 'vitest';
import { RECON_TOOLS, reconToolId, reconRequest } from './recon';

describe('OI recon privacy policy', () => {
  it('does not expose reader self-location as an assistant tool', () => {
    expect(RECON_TOOLS).not.toContain('self_track');
    expect(reconToolId('self_track')).toBeNull();
    expect(reconToolId('locate')).toBeNull();
  });

  it('keeps explicitly targeted public lookups available', () => {
    expect(reconToolId('shodan')).toBe('shodan');
    expect(reconRequest('dns', 'example.com')).toEqual({ url: '/api/osint/dns?domain=example.com' });
  });
});
