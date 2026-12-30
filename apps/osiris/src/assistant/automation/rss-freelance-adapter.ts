import type { FreelanceJob, FreelanceSourceAdapter } from './freelance-agent';
import { safeFetch } from '@/lib/ssrf-guard';

function decodeXml(str: string): string {
  return str
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, '$1')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .trim();
}

function extractTag(block: string, tag: string): string {
  const m = block.match(new RegExp(`<${tag}[^>]*>([\\s\\S]*?)</${tag}>`, 'i'));
  return m ? decodeXml(m[1]) : '';
}

export function parseRssJobs(xml: string, sourceName: string, defaultSkills: string[]): FreelanceJob[] {
  const items = xml.match(/<item[\s\S]*?<\/item>/gi) ?? [];
  return items.map((block, idx) => {
    const title = extractTag(block, 'title');
    const description = extractTag(block, 'description').replace(/<[^>]+>/g, ' ').slice(0, 1500);
    const url = extractTag(block, 'link');
    const pubDate = extractTag(block, 'pubDate') || new Date().toISOString();
    const guid = extractTag(block, 'guid') || url || `${sourceName}-${idx}`;

    return {
      jobId: guid,
      source: sourceName,
      title,
      description,
      url,
      requiredSkills: defaultSkills,
      publishedAt: pubDate,
    };
  }).filter((j) => j.title.length > 0 && j.url.startsWith('https://'));
}

async function readBoundedText(response: Response, maxBytes: number): Promise<string | null> {
  if (!response.body) return '';
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > maxBytes) {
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
  return new TextDecoder().decode(bytes);
}

export class RssFreelanceSourceAdapter implements FreelanceSourceAdapter {
  constructor(
    public readonly sourceName: string,
    private readonly feedUrl: string,
    private readonly defaultSkills: string[],
  ) {
    let parsed: URL;
    try {
      parsed = new URL(feedUrl);
    } catch {
      throw new Error('RSS feedUrl must be a valid HTTPS URL');
    }
    if (parsed.protocol !== 'https:' || !parsed.hostname || parsed.username || parsed.password) {
      throw new Error('RSS feedUrl must be HTTPS without embedded credentials');
    }
  }

  async fetchRecentJobs(limit = 10): Promise<FreelanceJob[]> {
    if (!Number.isInteger(limit) || limit < 1 || limit > 100) return [];
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10_000);
    try {
      const res = await safeFetch(this.feedUrl, { signal: controller.signal, headers: { Accept: 'application/rss+xml, application/xml;q=0.9, text/xml;q=0.8' }, maxRedirects: 2 });
      if (!res.ok) return [];
      const length = Number(res.headers.get('content-length') || 0);
      if (length > 2_000_000) return [];
      const xml = await readBoundedText(res, 2_000_000);
      if (xml === null) return [];
      return parseRssJobs(xml, this.sourceName, this.defaultSkills).slice(0, limit);
    } catch {
      return [];
    } finally {
      clearTimeout(timer);
    }
  }
}
