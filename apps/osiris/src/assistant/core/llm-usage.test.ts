import { describe, expect, it } from 'vitest';
import {
  normalizeGeminiUsage,
  normalizeOllamaUsage,
  normalizeOpenAiUsage,
} from './llm-usage';

describe('normalized LLM provider usage', () => {
  it('normalizes Gemini usage metadata', () => {
    expect(normalizeGeminiUsage({
      promptTokenCount: 120,
      candidatesTokenCount: 30,
      totalTokenCount: 150,
    })).toEqual({ promptTokens: 120, completionTokens: 30, totalTokens: 150 });
  });

  it('normalizes Ollama evaluation counters and derives total when both are present', () => {
    expect(normalizeOllamaUsage({
      prompt_eval_count: 81,
      eval_count: 19,
    })).toEqual({ promptTokens: 81, completionTokens: 19, totalTokens: 100 });
  });

  it('normalizes OpenAI-compatible usage metadata', () => {
    expect(normalizeOpenAiUsage({
      prompt_tokens: 44,
      completion_tokens: 16,
      total_tokens: 60,
    })).toEqual({ promptTokens: 44, completionTokens: 16, totalTokens: 60 });
  });

  it('omits unavailable or invalid counters instead of inventing values', () => {
    expect(normalizeGeminiUsage({ promptTokenCount: -1, totalTokenCount: 'unknown' })).toBeUndefined();
    expect(normalizeOllamaUsage({ prompt_eval_count: 7.5, eval_count: null })).toBeUndefined();
    expect(normalizeOpenAiUsage({ prompt_tokens: 8 })).toEqual({ promptTokens: 8 });
    expect(normalizeGeminiUsage(null)).toBeUndefined();
  });

  it('does not overflow safe integer totals', () => {
    expect(normalizeOllamaUsage({
      prompt_eval_count: Number.MAX_SAFE_INTEGER,
      eval_count: 1,
    })).toEqual({
      promptTokens: Number.MAX_SAFE_INTEGER,
      completionTokens: 1,
      totalTokens: Number.MAX_SAFE_INTEGER + 1,
    });
  });
});
