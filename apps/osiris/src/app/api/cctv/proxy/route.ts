import { NextResponse } from 'next/server';

/**
 * Deliberately disabled.
 *
 * The previous upstream implementation replayed Referer headers to work
 * around camera-provider hotlink restrictions. OSIRIS must not bypass a
 * provider's access controls. Use the provider's own public page or a feed
 * explicitly documented for third-party embedding instead.
 */
export const dynamic = 'force-dynamic';

export async function GET() {
  return NextResponse.json(
    { error: 'Camera proxy disabled; open the camera operator page instead.' },
    { status: 410, headers: { 'Cache-Control': 'no-store' } },
  );
}
