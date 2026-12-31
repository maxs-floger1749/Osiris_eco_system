import { OSIRIS_UA } from './httpJson';

/**
 * OSIRIS — the outbound client used by the camera and flight routes.
 *
 * The module name is historical. It does *not* spoof a browser fingerprint and
 * it does not retry around a 429: the repository's rules forbid evading rate
 * limits or terms, and the upstreams these routes read (TfL, Rijkswaterstaat,
 * TxDOT, adsb.fi, OpenSky) all publish a contact-based usage policy. What this
 * client does provide is what those policies actually ask for — one clearly
 * identifying User-Agent, an explicit Accept header so an upstream can answer
 * with JSON instead of an HTML error page, no caching, and the caller's own
 * AbortSignal honoured so a slow upstream cannot pin a request forever.
 */

export const STEALTH_UA = OSIRIS_UA;

const BASE_HEADERS: Record<string, string> = {
  'User-Agent': STEALTH_UA,
  Accept: 'application/json, text/plain;q=0.9, */*;q=0.8',
  'Accept-Language': 'en;q=0.9, ru;q=0.8',
};

/** Request headers for an upstream call; `extra` wins on conflict. */
export function stealthHeaders(extra: Record<string, string> = {}): Record<string, string> {
  return { ...BASE_HEADERS, ...extra };
}

function normalise(headers: HeadersInit | undefined): Record<string, string> {
  if (!headers) return {};
  if (headers instanceof Headers) return Object.fromEntries(headers.entries());
  if (Array.isArray(headers)) return Object.fromEntries(headers);
  return headers as Record<string, string>;
}

/**
 * Fetch with OSIRIS headers. Non-2xx answers are returned, not thrown: every
 * caller inspects `res.ok` itself so it can report which region failed.
 */
export async function stealthFetch(
  input: string | URL,
  init: RequestInit = {},
): Promise<Response> {
  const url = input instanceof URL ? input : new URL(input);
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    throw new Error(`stealthFetch refuses ${url.protocol} URLs`);
  }
  return fetch(url, {
    ...init,
    cache: 'no-store',
    headers: stealthHeaders(normalise(init.headers)),
  });
}
