import { randomUUID } from 'node:crypto';
import type {
  ApprovalRequest,
  AssistantTask,
  ClientPlatform,
  ExecutionBudget,
  TaskStep,
} from './task-types';
import type { ToolRegistry } from './tool-registry';
import type { SyncEventInput } from '../sync/sync-types';
import type { LlmUsage } from './llm-usage';
import type { ExternalRequestBudget } from '../tools/tool-contract';

export interface PlannedAction {
  title: string;
  toolName: string;
  input: Record<string, unknown>;
}

export interface PlannerResult {
  actions: PlannedAction[];
  usage?: LlmUsage;
  provider?: string;
}

export interface TaskPlanner {
  plan(task: AssistantTask, signal?: AbortSignal): Promise<PlannedAction[] | PlannerResult>;
}

export interface TaskStore {
  save(task: AssistantTask): Promise<void>;
  get(taskId: string): Promise<AssistantTask | undefined>;
  saveApproval(approval: ApprovalRequest): Promise<void>;
  getApproval(approvalId: string): Promise<ApprovalRequest | undefined>;
  resolveApprovalAtomic(approvalId: string, decision: 'approved' | 'rejected', deviceId: string, decidedAt: string): Promise<'approved' | 'rejected' | 'expired' | undefined>;
}

export interface SyncPublisher {
  publish(userId: string, event: SyncEventInput): Promise<void>;
}

export interface CreateTaskInput {
  userId: string;
  projectId?: string;
  originDeviceId: string;
  originPlatform: ClientPlatform;
  inputMode: 'text' | 'voice';
  prompt: string;
  grantedScopes: string[];
  budget?: Partial<ExecutionBudget>;
}

const DEFAULT_BUDGET: ExecutionBudget = {
  maxSteps: 10,
  maxToolCallsPerStep: 4,
  maxTotalTokens: 120_000,
  timeoutMs: 180_000,
  maxExternalRequests: 25,
};

export class IntelligenceOrchestrator {
  private readonly activeAbortControllers = new Map<string, AbortController>();
  private readonly activeTaskRuns = new Map<string, Promise<AssistantTask>>();
  private readonly plannedQueues = new Map<string, PlannedAction[]>();

  constructor(
    private readonly store: TaskStore,
    private readonly registry: ToolRegistry,
    private readonly planner: TaskPlanner,
    private readonly sync: SyncPublisher,
  ) {}

  async submitTask(input: CreateTaskInput): Promise<AssistantTask> {
    const budget = { ...DEFAULT_BUDGET, ...input.budget };
    for (const [name, value] of Object.entries(budget)) {
      if (!Number.isSafeInteger(value) || value <= 0) {
        throw new Error(`Invalid execution budget ${name}: expected a positive safe integer`);
      }
    }
    if (budget.maxSteps > 100 || budget.maxToolCallsPerStep > 100 ||
        budget.maxTotalTokens > 10_000_000 || budget.timeoutMs > 30 * 60_000 ||
        budget.maxExternalRequests > 10_000) {
      throw new Error('Execution budget exceeds the configured safety ceiling');
    }
    const now = new Date().toISOString();
    const task: AssistantTask = {
      taskId: randomUUID(),
      projectId: input.projectId,
      userId: input.userId,
      originDeviceId: input.originDeviceId,
      originPlatform: input.originPlatform,
      inputMode: input.inputMode,
      prompt: input.prompt,
      status: 'queued',
      budget,
      grantedScopes: [...input.grantedScopes],
      steps: [],
      createdAt: now,
      updatedAt: now,
      version: 1,
    };

    await this.store.save(task);
    await this.sync.publish(task.userId, { type: 'task.updated', task });
    return task;
  }

  runTask(taskId: string): Promise<AssistantTask> {
    const active = this.activeTaskRuns.get(taskId);
    if (active) return active;
    const run = this.runTaskInternal(taskId);
    this.activeTaskRuns.set(taskId, run);
    void run.finally(() => {
      if (this.activeTaskRuns.get(taskId) === run) this.activeTaskRuns.delete(taskId);
    }).catch(() => undefined);
    return run;
  }

  private async runTaskInternal(taskId: string): Promise<AssistantTask> {
    const task = await this.store.get(taskId);
    if (!task) throw new Error(`Task not found: ${taskId}`);
    // Terminal and approval-waiting tasks require an explicit state transition;
    // replaying them here could create duplicate approvals or repeat side effects.
    if (task.status === 'cancelled' || task.status === 'completed' ||
        task.status === 'failed' || task.status === 'awaiting_approval') return task;

    const abortController = new AbortController();
    this.activeAbortControllers.set(taskId, abortController);
    const globalTimer = this.startTaskDeadline(task, abortController);

    try {
      if (task.steps.some((step) => step.status === 'running')) {
        const interrupted = task.steps.find((step) => step.status === 'running')!;
        interrupted.status = 'failed';
        interrupted.finishedAt = new Date().toISOString();
        interrupted.error = 'Execution was interrupted; automatic replay is blocked to prevent duplicate external effects. Reconcile this step manually.';
        task.status = 'failed';
        task.resultSummary = interrupted.error;
        await this.persistAndNotify(task);
        return task;
      }

      if (task.status === 'queued' || (task.status === 'planning' && task.steps.length === 0)) {
        task.status = 'planning';
        await this.persistAndNotify(task);

        const planned = await this.planner.plan(task, abortController.signal);
        const actions = Array.isArray(planned) ? planned : planned.actions;
        const usage = Array.isArray(planned) ? undefined : planned.usage;
        const provider = Array.isArray(planned) ? undefined : planned.provider;
        if (usage) {
          const promptTokens = Number.isSafeInteger(usage.promptTokens) && (usage.promptTokens ?? -1) >= 0 ? usage.promptTokens : undefined;
          const completionTokens = Number.isSafeInteger(usage.completionTokens) && (usage.completionTokens ?? -1) >= 0 ? usage.completionTokens : undefined;
          const reportedTotal = Number.isSafeInteger(usage.totalTokens) && (usage.totalTokens ?? -1) >= 0 ? usage.totalTokens : undefined;
          const derivedTotal = promptTokens !== undefined && completionTokens !== undefined ? promptTokens + completionTokens : undefined;
          const totalTokens = reportedTotal ?? (derivedTotal !== undefined && Number.isSafeInteger(derivedTotal) ? derivedTotal : undefined);
          task.llmUsage = {
            ...(promptTokens !== undefined ? { promptTokens } : {}),
            ...(completionTokens !== undefined ? { completionTokens } : {}),
            ...(totalTokens !== undefined ? { totalTokens } : {}),
          };
          task.llmProvider = typeof provider === 'string' && provider.trim() ? provider.trim().slice(0, 80) : undefined;
          await this.persistAndNotify(task);
          if (totalTokens !== undefined && totalTokens > task.budget.maxTotalTokens) {
            throw new Error(`Planner exceeded the task token budget (${totalTokens} > ${task.budget.maxTotalTokens})`);
          }
        }
        if (actions.length > task.budget.maxSteps) {
          throw new Error(`Plan exceeds maxSteps budget (${actions.length} > ${task.budget.maxSteps})`);
        }
        this.plannedQueues.set(taskId, [...actions]);
        task.steps = actions.map((a, idx) => ({
          stepId: randomUUID(),
          order: idx + 1,
          title: a.title,
          toolName: a.toolName,
          status: 'pending',
          actionInput: structuredClone(a.input),
        }));
      }

      return await this.executeRemainingSteps(task, abortController.signal);
    } catch (err) {
      // A stale-version conflict means another worker has advanced this task.
      // Do not write a locally derived "failed" state over that worker's newer state.
      if (err instanceof Error && /stale task version/i.test(err.message)) throw err;
      task.status = abortController.signal.aborted ? 'cancelled' : 'failed';
      task.resultSummary = err instanceof Error ? err.message : String(err);
      await this.persistAndNotify(task);
      return task;
    } finally {
      clearTimeout(globalTimer);
      this.activeAbortControllers.delete(taskId);
    }
  }

  async resolveApproval(
    approvalId: string,
    decision: 'approved' | 'rejected',
    deviceId: string,
  ): Promise<AssistantTask> {
    const approval = await this.store.getApproval(approvalId);
    if (!approval) throw new Error(`Approval not found: ${approvalId}`);
    if (approval.status !== 'pending') throw new Error(`Approval already resolved: ${approval.status}`);
    const task = await this.store.get(approval.taskId);
    if (!task) throw new Error(`Task not found: ${approval.taskId}`);
    if (task.pendingApproval?.approvalId !== approval.approvalId) {
      throw new Error('Approval does not match the task current pending approval.');
    }

    const decidedAt = new Date().toISOString();
    const resolved = await this.store.resolveApprovalAtomic(
      approvalId,
      decision,
      deviceId,
      decidedAt,
    );
    if (!resolved) {
      throw new Error('Approval was already resolved or is no longer pending.');
    }
    if (resolved === 'expired') {
      approval.status = 'expired';
      approval.decidedByDeviceId = deviceId;
      approval.decidedAt = decidedAt;
      task.pendingApproval = approval;
      task.status = 'failed';
      task.resultSummary = 'Approval expired; the protected action was not executed.';
      await this.persistAndNotify(task);
      throw new Error('Approval has expired; request a fresh approval before continuing.');
    }
    approval.status = resolved;
    approval.decidedByDeviceId = deviceId;
    approval.decidedAt = decidedAt;
    await this.sync.publish(task.userId, {
      type: 'approval.resolved',
      approvalId: approval.approvalId,
      status: approval.status,
    });

    if (decision === 'rejected') {
      const step = task.steps.find((s) => s.stepId === approval.stepId);
      if (step) step.status = 'skipped';
      task.pendingApproval = undefined;
      task.status = 'cancelled';
      task.resultSummary = `Операция «${approval.actionTitle}» отклонена пользователем.`;
      await this.persistAndNotify(task);
      this.plannedQueues.delete(task.taskId);
      return task;
    }

    task.pendingApproval = undefined;
    task.status = 'running';
    await this.persistAndNotify(task);

    const abortController = new AbortController();
    this.activeAbortControllers.set(task.taskId, abortController);
    const globalTimer = this.startTaskDeadline(task, abortController);
    try {
      return await this.executeRemainingSteps(task, abortController.signal, true);
    } finally {
      clearTimeout(globalTimer);
      this.activeAbortControllers.delete(task.taskId);
    }
  }

  async cancelTask(taskId: string, reason = 'Cancelled by user'): Promise<AssistantTask> {
    const task = await this.store.get(taskId);
    if (!task) throw new Error(`Task not found: ${taskId}`);
    this.activeAbortControllers.get(taskId)?.abort();
    this.plannedQueues.delete(taskId);
    task.status = 'cancelled';
    task.pendingApproval = undefined;
    task.resultSummary = reason;
    await this.persistAndNotify(task);
    return task;
  }

  private startTaskDeadline(task: AssistantTask, controller: AbortController): ReturnType<typeof setTimeout> {
    const createdAt = Date.parse(task.createdAt);
    const elapsedMs = Number.isFinite(createdAt) ? Math.max(0, Date.now() - createdAt) : 0;
    const remainingMs = task.budget.timeoutMs - elapsedMs;
    if (remainingMs <= 0) {
      controller.abort();
      return setTimeout(() => undefined, 0);
    }
    return setTimeout(() => controller.abort(), remainingMs);
  }

  private async executeRemainingSteps(
    task: AssistantTask,
    abortSignal: AbortSignal,
    approvedCurrentStep = false,
  ): Promise<AssistantTask> {
    const queue = this.plannedQueues.get(task.taskId) ?? task.steps.map((step) => ({
      title: step.title,
      toolName: step.toolName ?? '',
      input: step.actionInput ?? {},
    }));
    const grantedScopes = task.grantedScopes ?? [];
    let externalRequestsUsed = Number.isSafeInteger(task.externalRequestsUsed) && (task.externalRequestsUsed ?? -1) >= 0
      ? task.externalRequestsUsed!
      : 0;
    const externalRequestBudget: ExternalRequestBudget = {
      tryConsume: () => {
        if (abortSignal.aborted || externalRequestsUsed >= task.budget.maxExternalRequests) return false;
        externalRequestsUsed += 1;
        task.externalRequestsUsed = externalRequestsUsed;
        return true;
      },
      get used() { return externalRequestsUsed; },
      get remaining() { return Math.max(0, task.budget.maxExternalRequests - externalRequestsUsed); },
    };
    task.status = 'running';
    await this.persistAndNotify(task);

    for (let i = 0; i < task.steps.length; i++) {
      if (abortSignal.aborted) {
        task.status = 'cancelled';
        await this.persistAndNotify(task);
        return task;
      }

      const step: TaskStep = task.steps[i];
      if (step.status === 'completed' || step.status === 'skipped') continue;

      const action = queue[i] ?? (step.toolName ? { title: step.title, toolName: step.toolName, input: step.actionInput ?? {} } : undefined);
      const tool = action ? this.registry.get(action.toolName) : undefined;
      if (!action || !tool) {
        step.status = 'failed';
        step.error = `Tool not found: ${action?.toolName ?? 'unknown'}`;
        task.status = 'failed';
        await this.persistAndNotify(task);
        return task;
      }

      if (tool.riskLevel !== 'read' && !(approvedCurrentStep && step.status === 'awaiting_approval')) {
        const approval: ApprovalRequest = {
          approvalId: randomUUID(),
          taskId: task.taskId,
          stepId: step.stepId,
          riskLevel: tool.riskLevel,
          actionTitle: step.title,
          targetResource: tool.name,
          summary: `Запуск инструмента ${tool.name} (уровень риска: ${tool.riskLevel})`,
          expiresAt: new Date(Date.now() + 15 * 60_000).toISOString(),
          status: 'pending',
        };
        step.status = 'awaiting_approval';
        task.status = 'awaiting_approval';
        task.pendingApproval = approval;
        await this.store.saveApproval(approval);
        await this.persistAndNotify(task);
        await this.sync.publish(task.userId, { type: 'approval.required', approval });
        return task;
      }

      approvedCurrentStep = false;
      step.status = 'running';
      step.startedAt = new Date().toISOString();
      await this.persistAndNotify(task);

      const res = await this.registry.executeWithTimeout(action.toolName, action.input, {
        taskId: task.taskId,
        userId: task.userId,
        deviceId: task.originDeviceId,
        abortSignal,
        grantedScopes,
        externalRequestBudget,
      });
      task.externalRequestsUsed = externalRequestBudget.used;

      step.finishedAt = new Date().toISOString();
      if (!res.ok) {
        step.status = 'failed';
        step.error = res.errorMessage ?? res.errorCode ?? 'Tool failed';
        task.status = 'failed';
        task.resultSummary = step.error;
        await this.persistAndNotify(task);
        return task;
      }

      step.status = 'completed';
      await this.persistAndNotify(task);
    }

    task.status = 'completed';
    task.resultSummary = 'Все этапы задачи успешно выполнены.';
    this.plannedQueues.delete(task.taskId);
    await this.persistAndNotify(task);
    return task;
  }

  private async persistAndNotify(task: AssistantTask): Promise<void> {
    task.version += 1;
    task.updatedAt = new Date().toISOString();
    await this.store.save(task);
    await this.sync.publish(task.userId, { type: 'task.updated', task });
  }
}
