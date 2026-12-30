/**
 * Compatibility wrapper for legacy imports.
 *
 * This deliberately does not spoof X-Forwarded-For, X-Real-IP, residential
 * addresses, browser fingerprints, or other identity headers. Providers must
 * see the real network peer; callers must respect their published limits.
 */
const DEFAULT_HEADERS: Record<string, string> = {
  'User-Agent': 'Mozilla/5.0 (compatible; OSIRIS/1.0)',
  'Accept': '*/*',
};

export function stealthHeaders(extraHeaders?: HeadersInit): Record<string, string> {
  const headers = new Headers(DEFAULT_HEADERS);
  if (extraHeaders) new Headers(extraHeaders).forEach((value, key) => headers.set(key, value));
  return Object.fromEntries(headers.entries());
}

export async function stealthFetch(
  input: string | URL | Request,
  init: RequestInit = {},
): Promise<Response> {
  const headers = new Headers(input instanceof Request ? input.headers : undefined);
  new Headers(init.headers).forEach((value, key) => headers.set(key, value));
  for (const [key, value] of Object.entries(DEFAULT_HEADERS)) {
    if (!headers.has(key)) headers.set(key, value);
  }

  const controller = new AbortController();
  const parentSignal = init.signal;
  const abortFromParent = () => controller.abort(parentSignal?.reason);
  if (parentSignal?.aborted) abortFromParent();
  else parentSignal?.addEventListener('abort', abortFromParent, { once: true });

  const timeout = setTimeout(() => controller.abort(new Error('OSIRIS fetch timeout')), 30_000);
  try {
    return await fetch(input, { ...init, headers, signal: controller.signal });
  } finally {
    clearTimeout(timeout);
    parentSignal?.removeEventListener('abort', abortFromParent);
  }
}
