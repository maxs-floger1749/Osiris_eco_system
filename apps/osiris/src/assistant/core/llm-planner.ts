import type { PlannedAction, TaskPlanner } from './orchestrator';
import type { AssistantTask } from './task-types';
import type { ToolRegistry } from './tool-registry';
import type { FreelanceJob, FreelanceWorker, FreelanceWorkResult } from '../automation/freelance-agent';
import { normalizeGeminiUsage } from './llm-usage';

export interface GeminiClientConfig {
  apiKey: string;
  model?: string;
}

async function callGeminiJson(config: GeminiClientConfig, systemPrompt: string, userPrompt: string, signal?: AbortSignal): Promise<{ text: string; usage?: ReturnType<typeof normalizeGeminiUsage> }> {
  const model = config.model ?? 'gemini-2.5-flash';
  const url = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent`;

  const res = await fetch(url, {
    method: 'POST',
    signal,
    headers: {
      'Content-Type': 'application/json',
      'x-goog-api-key': config.apiKey,
    },
    body: JSON.stringify({
      systemInstruction: { parts: [{ text: systemPrompt }] },
      contents: [{ role: 'user', parts: [{ text: userPrompt }] }],
      generationConfig: { responseMimeType: 'application/json', temperature: 0.2 },
    }),
  });

  if (!res.ok) {
    throw new Error(`Gemini API HTTP ${res.status}`);
  }
  const data = (await res.json()) as any;
  const text = data?.candidates?.[0]?.content?.parts?.[0]?.text;
  if (typeof text !== 'string' || !text.trim()) {
    throw new Error('Empty Gemini response');
  }
  return { text, usage: normalizeGeminiUsage(data?.usageMetadata) };
}

export class LlmTaskPlanner implements TaskPlanner {
  constructor(
    private readonly registry: ToolRegistry,
    private readonly config: GeminiClientConfig,
  ) {}

  async plan(task: AssistantTask, signal?: AbortSignal): Promise<{ actions: PlannedAction[]; usage?: ReturnType<typeof normalizeGeminiUsage>; provider: string }> {
    const tools = this.registry.list();
    const systemPrompt = [
      'Ты планировщик задач OSIRIS. Верни JSON-массив шагов: [{"title":"...","toolName":"...","input":{}}].',
      'Используй ТОЛЬКО инструменты из списка доступных. Не придумывай несуществующие toolName.',
      `Доступные инструменты: ${JSON.stringify(tools)}`,
    ].join('\n');

    const response = await callGeminiJson(this.config, systemPrompt, `Задача пользователя: ${task.prompt}`, signal);
    const parsed = JSON.parse(response.text) as unknown;
    if (!Array.isArray(parsed)) {
      throw new Error('Planner returned non-array JSON');
    }
    const maxSteps = task.budget?.maxSteps ?? 10;
    if (parsed.length > maxSteps) {
      throw new Error(`Planner exceeded the task step budget (${parsed.length} > ${maxSteps})`);
    }
    const available = new Set(tools.map((tool) => tool.name));
    const actions = parsed.map((item, index): PlannedAction => {
      if (!item || typeof item !== 'object' || Array.isArray(item)) {
        throw new Error(`Invalid planner step at index ${index}`);
      }
      const candidate = item as Record<string, unknown>;
      if (typeof candidate.title !== 'string' || !candidate.title.trim() ||
          typeof candidate.toolName !== 'string' || !candidate.toolName.trim()) {
        throw new Error(`Planner step ${index} is missing title or toolName`);
      }
      if (!available.has(candidate.toolName)) {
        throw new Error(`Planner selected unavailable tool: ${candidate.toolName}`);
      }
      if (candidate.input !== undefined &&
          (!candidate.input || typeof candidate.input !== 'object' || Array.isArray(candidate.input))) {
        throw new Error(`Planner input for step ${index} must be an object`);
      }
      return {
        title: candidate.title.trim().slice(0, 140),
        toolName: candidate.toolName,
        input: (candidate.input ?? {}) as Record<string, unknown>,
      };
    });
    return { actions, usage: response.usage, provider: 'gemini' };
  }
}

export class LlmFreelanceWorker implements FreelanceWorker {
  constructor(private readonly config: GeminiClientConfig) {}

  async executeJob(job: FreelanceJob): Promise<FreelanceWorkResult> {
    const systemPrompt = [
      'Ты автономный исполнитель OSIRIS. Оцени и выполни фриланс-задачу честно.',
      'Если не хватает данных, доступа или инструментов — прямо перечисли в incompleteOrBlocked и поставь ok=false.',
      'Формат JSON: {"ok":boolean,"completedParts":string[],"incompleteOrBlocked":[{"item":string,"reason":string}],"draftDeliverable":string,"failureCategory":"missing_tool"|"insufficient_knowledge"|"spec_ambiguity"|"execution_error"}',
    ].join('\n');

    try {
      const response = await callGeminiJson(
        this.config,
        systemPrompt,
        `Заказ: ${job.title}\nНавыки: ${job.requiredSkills.join(', ')}\nОписание: ${job.description}`,
      );
      const parsed = JSON.parse(response.text) as Partial<FreelanceWorkResult>;
      return {
        jobId: job.jobId,
        ok: Boolean(parsed.ok),
        completedParts: Array.isArray(parsed.completedParts) ? parsed.completedParts : [],
        incompleteOrBlocked: Array.isArray(parsed.incompleteOrBlocked) ? parsed.incompleteOrBlocked : [],
        draftDeliverable: typeof parsed.draftDeliverable === 'string' ? parsed.draftDeliverable : undefined,
        failureCategory: parsed.failureCategory,
      };
    } catch (err) {
      return {
        jobId: job.jobId,
        ok: false,
        completedParts: [],
        incompleteOrBlocked: [
          { item: 'Выполнение LLM-плана', reason: err instanceof Error ? err.message : String(err) },
        ],
        failureCategory: 'execution_error',
      };
    }
  }
}
