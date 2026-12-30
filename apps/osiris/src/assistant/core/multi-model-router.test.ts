import { afterEach, describe, expect, it, vi } from 'vitest';
import { MultiModelRouter } from './multi-model-router';

afterEach(() => vi.unstubAllGlobals());

describe('MultiModelRouter usage propagation', () => {
  it('returns normalized Gemini usage with the selected provider', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
      candidates: [{ content: { parts: [{ text: '{"ok":true}' }] } }],
      usageMetadata: {
        promptTokenCount: 90,
        candidatesTokenCount: 10,
        totalTokenCount: 100,
      },
    }), { status: 200 })));
    const router = new MultiModelRouter([{
      name: 'gemini-primary',
      kind: 'gemini',
      baseUrl: 'https://generativelanguage.googleapis.com/v1beta',
      model: 'gemini-test',
      apiKey: 'test',
    }]);

    await expect(router.completeJson('system', 'user')).resolves.toEqual({
      provider: 'gemini-primary',
      text: '{"ok":true}',
      usage: { promptTokens: 90, completionTokens: 10, totalTokens: 100 },
    });
  });

  it('returns normalized OpenAI-compatible usage', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
      choices: [{ message: { content: '{"ok":true}' } }],
      usage: { prompt_tokens: 11, completion_tokens: 9, total_tokens: 20 },
    }), { status: 200 })));
    const router = new MultiModelRouter([{
      name: 'local-compatible',
      kind: 'openai_compatible',
      baseUrl: 'http://127.0.0.1:1234/v1',
      model: 'local-model',
    }]);

    await expect(router.completeJson('system', 'user')).resolves.toEqual({
      provider: 'local-compatible',
      text: '{"ok":true}',
      usage: { promptTokens: 11, completionTokens: 9, totalTokens: 20 },
    });
  });

  it('keeps a successful response usable when the provider omits usage', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
      choices: [{ message: { content: '{"ok":true}' } }],
    }), { status: 200 })));
    const router = new MultiModelRouter([{
      name: 'provider-without-usage',
      kind: 'openai_compatible',
      baseUrl: 'http://127.0.0.1:1234/v1',
      model: 'local-model',
    }]);

    await expect(router.completeJson('system', 'user')).resolves.toEqual({
      provider: 'provider-without-usage',
      text: '{"ok":true}',
      usage: undefined,
    });
  });
});
