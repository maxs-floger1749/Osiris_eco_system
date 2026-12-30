export interface LlmUsage {
  promptTokens?: number;
  completionTokens?: number;
  totalTokens?: number;
}

function finiteTokenCount(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
    ? value
    : undefined;
}

function normalizeUsage(
  prompt: unknown,
  completion: unknown,
  total: unknown,
): LlmUsage | undefined {
  const promptTokens = finiteTokenCount(prompt);
  const completionTokens = finiteTokenCount(completion);
  const reportedTotal = finiteTokenCount(total);
  const derivedTotal = promptTokens !== undefined && completionTokens !== undefined
    ? promptTokens + completionTokens
    : undefined;
  const totalTokens = reportedTotal ?? finiteTokenCount(derivedTotal);
  if (promptTokens === undefined && completionTokens === undefined && totalTokens === undefined) {
    return undefined;
  }
  return {
    ...(promptTokens !== undefined ? { promptTokens } : {}),
    ...(completionTokens !== undefined ? { completionTokens } : {}),
    ...(totalTokens !== undefined ? { totalTokens } : {}),
  };
}

export function normalizeGeminiUsage(metadata: unknown): LlmUsage | undefined {
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) return undefined;
  const usage = metadata as Record<string, unknown>;
  return normalizeUsage(
    usage.promptTokenCount,
    usage.candidatesTokenCount,
    usage.totalTokenCount,
  );
}

export function normalizeOllamaUsage(response: unknown): LlmUsage | undefined {
  if (!response || typeof response !== 'object' || Array.isArray(response)) return undefined;
  const usage = response as Record<string, unknown>;
  return normalizeUsage(usage.prompt_eval_count, usage.eval_count, undefined);
}

export function normalizeOpenAiUsage(metadata: unknown): LlmUsage | undefined {
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) return undefined;
  const usage = metadata as Record<string, unknown>;
  return normalizeUsage(usage.prompt_tokens, usage.completion_tokens, usage.total_tokens);
}
