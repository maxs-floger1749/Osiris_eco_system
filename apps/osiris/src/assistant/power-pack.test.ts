import { describe, expect, it } from 'vitest';
import { TelegramControlBot } from './automation/telegram-control-bot';
import { MultiModelRouter } from './core/multi-model-router';
import { SelfImprovementEngine } from './self/improvement-engine';
import type { IntelligenceOrchestrator } from './core/orchestrator';

describe('TelegramControlBot', () => {
  it('ignores messages from unauthorized Telegram user IDs', async () => {
    const fakeOrch = {} as IntelligenceOrchestrator;
    const bot = new TelegramControlBot(
      { botToken: 'test', allowedUserId: 12345, osirisUserId: 'u1', deviceId: 'd1' },
      fakeOrch,
    );
    const res = await bot.handleUpdate({
      update_id: 1,
      message: { message_id: 1, from: { id: 99999 }, chat: { id: 99999 }, text: 'hack' },
    });
    expect(res).toBe('ignored');
  });
});

describe('MultiModelRouter', () => {
  it('falls back to backup provider when primary fails', async () => {
    const origFetch = globalThis.fetch;
    let calls = 0;
    globalThis.fetch = (async () => {
      calls += 1;
      if (calls === 1) return new Response('error', { status: 503 });
      return new Response(JSON.stringify({ choices: [{ message: { content: '{"ok":true}' } }] }), { status: 200 });
    }) as typeof fetch;

    try {
      const router = new MultiModelRouter([
        { name: 'gemini', kind: 'gemini', baseUrl: 'https://generativelanguage.googleapis.com/v1beta', model: 'gemini-2.5-flash' },
        { name: 'ollama-local', kind: 'openai_compatible', baseUrl: 'http://127.0.0.1:11434/v1', model: 'qwen2.5-coder' },
      ]);
      const out = await router.completeJson('sys', 'user');
      expect(out.provider).toBe('ollama-local');
      expect(out.text).toBe('{"ok":true}');
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});


describe('SelfImprovementEngine path policy', () => {
  it('blocks protected paths even when reached through traversal segments', () => {
    const engine = new SelfImprovementEngine();
    expect(engine.isPathProtected('src/assistant/security/policy.ts')).toBe(true);
    expect(engine.isPathProtected('src/assistant/tmp/../security/policy.ts')).toBe(true);
    expect(engine.isPathProtected('.osiris_data/private.json')).toBe(true);
    expect(engine.isPathProtected('reports/audit.txt')).toBe(true);
  });

  it('blocks absolute and parent-relative paths', () => {
    const engine = new SelfImprovementEngine();
    expect(engine.isPathProtected('/tmp/patch.ts')).toBe(true);
    expect(engine.isPathProtected('../../outside.ts')).toBe(true);
  });
});
