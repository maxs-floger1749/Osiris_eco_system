import { describe, expect, it } from 'vitest';
import {
  IntelligenceOrchestrator,
  type SyncPublisher,
  type TaskPlanner,
  type TaskStore,
} from './orchestrator';
import { ToolRegistry } from './tool-registry';
import { SelfImprovementEngine } from '../self/improvement-engine';
import type { ApprovalRequest, AssistantTask } from './task-types';
import type { ToolResult } from '../tools/tool-contract';

function createMemoryDeps() {
  const tasks = new Map<string, AssistantTask>();
  const approvals = new Map<string, ApprovalRequest>();
  const events: unknown[] = [];

  const store: TaskStore = {
    async save(t) { tasks.set(t.taskId, structuredClone(t)); },
    async get(id) { const t = tasks.get(id); return t ? structuredClone(t) : undefined; },
    async saveApproval(a) { approvals.set(a.approvalId, structuredClone(a)); },
    async getApproval(id) { const a = approvals.get(id); return a ? structuredClone(a) : undefined; },
    async resolveApprovalAtomic(id, decision, deviceId, decidedAt) {
      const a = approvals.get(id);
      if (!a || a.status !== 'pending') return undefined;
      const expiry = Date.parse(a.expiresAt);
      const decisionTime = Date.parse(decidedAt);
      const status = Number.isFinite(expiry) && Number.isFinite(decisionTime) && expiry > decisionTime ? decision : 'expired';
      a.status = status;
      a.decidedByDeviceId = deviceId;
      a.decidedAt = decidedAt;
      approvals.set(id, structuredClone(a));
      return status;
    },
  };
  const sync: SyncPublisher = {
    async publish(_u, ev) { events.push(ev); },
  };
  return { store, sync, events };
}

describe('IntelligenceOrchestrator', () => {
  it.each([
    { timeoutMs: 0 },
    { maxSteps: -1 },
    { maxTotalTokens: 1.5 },
    { maxExternalRequests: Number.MAX_SAFE_INTEGER },
  ])('rejects invalid or unsafe execution budget overrides: %o', async (budget) => {
    const { store, sync } = createMemoryDeps();
    const runtime = new IntelligenceOrchestrator(store, new ToolRegistry(), { async plan() { return []; } }, sync);
    await expect(runtime.submitTask({
      userId: 'budget-user', originDeviceId: 'device', originPlatform: 'web',
      inputMode: 'text', prompt: 'test', grantedScopes: [], budget,
    })).rejects.toThrow(/budget/i);
  });

  it('rejects a planner response whose reported usage exceeds maxTotalTokens', async () => {
    const { store, sync } = createMemoryDeps();
    let executions = 0;
    const registry = new ToolRegistry();
    registry.register({
      name: 'memory.search', domain: 'memory', description: 'Search',
      riskLevel: 'read', requiredScopes: [], timeoutMs: 1000,
      async execute() { executions += 1; return { ok: true, untrustedExternalData: false, data: {} }; },
    });
    const runtime = new IntelligenceOrchestrator(store, registry, {
      async plan() {
        return { actions: [{ title: 'Search', toolName: 'memory.search', input: {} }], usage: { promptTokens: 80, completionTokens: 30, totalTokens: 110 }, provider: 'gemini' };
      },
    }, sync);
    const task = await runtime.submitTask({
      userId: 'u-token-budget', originDeviceId: 'd-owner', originPlatform: 'web',
      inputMode: 'text', prompt: 'Search', grantedScopes: [], budget: { maxTotalTokens: 100 },
    });
    const result = await runtime.runTask(task.taskId);
    expect(result.status).toBe('failed');
    expect(result.resultSummary).toContain('token budget');
    expect(executions).toBe(0);
  });

  it('persists normalized planner usage on the task before tool execution', async () => {
    const { store, sync } = createMemoryDeps();
    const registry = new ToolRegistry();
    registry.register({
      name: 'memory.search', domain: 'memory', description: 'Search',
      riskLevel: 'read', requiredScopes: [], timeoutMs: 1000,
      async execute() { return { ok: true, untrustedExternalData: false, data: {} }; },
    });
    const runtime = new IntelligenceOrchestrator(store, registry, {
      async plan() {
        return { actions: [{ title: 'Search', toolName: 'memory.search', input: {} }], usage: { promptTokens: 20, completionTokens: 10, totalTokens: 30 }, provider: 'gemini' };
      },
    }, sync);
    const task = await runtime.submitTask({
      userId: 'u-usage-record', originDeviceId: 'd-owner', originPlatform: 'web',
      inputMode: 'text', prompt: 'Search', grantedScopes: [],
    });
    const result = await runtime.runTask(task.taskId);
    expect(result.status).toBe('completed');
    expect(result.llmUsage).toEqual({ promptTokens: 20, completionTokens: 10, totalTokens: 30 });
    expect(result.llmProvider).toBe('gemini');
    expect((await store.get(task.taskId))?.llmUsage?.totalTokens).toBe(30);
  });

  it('enforces and persists the task outbound request budget when tools consume it', async () => {
    const { store, sync } = createMemoryDeps();
    const registry = new ToolRegistry();
    let outboundRequestsStarted = 0;
    registry.register({
      name: 'network.lookup', domain: 'network', description: 'Metered network lookup',
      riskLevel: 'read', requiredScopes: [], timeoutMs: 1000,
      async execute(_input, ctx) {
        if (!ctx.externalRequestBudget.tryConsume()) {
          return {
            ok: false,
            untrustedExternalData: false,
            errorCode: 'EXTERNAL_REQUEST_BUDGET_EXCEEDED',
            errorMessage: 'Outbound request budget exhausted',
          };
        }
        outboundRequestsStarted += 1;
        if (!ctx.externalRequestBudget.tryConsume()) {
          return {
            ok: false,
            untrustedExternalData: false,
            errorCode: 'EXTERNAL_REQUEST_BUDGET_EXCEEDED',
            errorMessage: 'Outbound request budget exhausted',
          };
        }
        outboundRequestsStarted += 1;
        return { ok: true, untrustedExternalData: false, data: {} };
      },
    });
    const runtime = new IntelligenceOrchestrator(store, registry, {
      async plan() {
        return [{ title: 'Lookup', toolName: 'network.lookup', input: {} }];
      },
    }, sync);
    const task = await runtime.submitTask({
      userId: 'u-request-budget', originDeviceId: 'd-owner', originPlatform: 'web',
      inputMode: 'text', prompt: 'Lookup', grantedScopes: [],
      budget: { maxExternalRequests: 1 },
    });

    const result = await runtime.runTask(task.taskId);
    expect(result.status).toBe('failed');
    expect(result.resultSummary).toContain('budget exhausted');
    expect(outboundRequestsStarted).toBe(1);
    expect(result.externalRequestsUsed).toBe(1);
    expect((await store.get(task.taskId))?.externalRequestsUsed).toBe(1);
  });

  it('accepts a valid bounded execution budget override', async () => {
    const { store, sync } = createMemoryDeps();
    const runtime = new IntelligenceOrchestrator(store, new ToolRegistry(), { async plan() { return []; } }, sync);
    const task = await runtime.submitTask({
      userId: 'budget-user', originDeviceId: 'device', originPlatform: 'web',
      inputMode: 'text', prompt: 'test', grantedScopes: [],
      budget: { maxSteps: 3, timeoutMs: 30_000 },
    });
    expect(task.budget.maxSteps).toBe(3);
    expect(task.budget.timeoutMs).toBe(30_000);
    expect(task.budget.maxTotalTokens).toBe(120_000);
  });
  it('shares one in-flight run for concurrent calls on the same orchestrator', async () => {
    const { store, sync } = createMemoryDeps();
    let plannerCalls = 0;
    let releasePlanner!: () => void;
    const plannerGate = new Promise<void>((resolve) => { releasePlanner = resolve; });
    const planner: TaskPlanner = {
      async plan() {
        plannerCalls += 1;
        await plannerGate;
        return [];
      },
    };
    const runtime = new IntelligenceOrchestrator(store, new ToolRegistry(), planner, sync);
    const task = await runtime.submitTask({
      userId: 'u-singleflight',
      originDeviceId: 'd-owner',
      originPlatform: 'web',
      inputMode: 'text',
      prompt: 'Run once',
      grantedScopes: [],
    });

    const first = runtime.runTask(task.taskId);
    const second = runtime.runTask(task.taskId);
    expect(second).toBe(first);
    releasePlanner();
    const [a, b] = await Promise.all([first, second]);
    expect(plannerCalls).toBe(1);
    expect(a.status).toBe('completed');
    expect(b.status).toBe('completed');
  });

  it('does not create duplicate approvals when an approval-waiting task is invoked again', async () => {
    const { store, sync, events } = createMemoryDeps();
    const registry = new ToolRegistry();
    registry.register({
      name: 'notes.write',
      domain: 'documents',
      description: 'Write note',
      riskLevel: 'write',
      requiredScopes: ['notes:write'],
      timeoutMs: 2000,
      async execute() { return { ok: true, untrustedExternalData: false, data: {} }; },
    });
    const planner: TaskPlanner = {
      async plan() {
        return [{ title: 'Save note', toolName: 'notes.write', input: {} }];
      },
    };
    const runtime = new IntelligenceOrchestrator(store, registry, planner, sync);
    const task = await runtime.submitTask({
      userId: 'u-awaiting', originDeviceId: 'd-owner', originPlatform: 'web',
      inputMode: 'text', prompt: 'Save note', grantedScopes: ['notes:write'],
    });

    const paused = await runtime.runTask(task.taskId);
    const approvalId = paused.pendingApproval?.approvalId;
    const repeated = await runtime.runTask(task.taskId);

    expect(repeated.status).toBe('awaiting_approval');
    expect(repeated.pendingApproval?.approvalId).toBe(approvalId);
    expect(events.filter((event) => (event as { type?: string }).type === 'approval.required')).toHaveLength(1);
  });

  it('does not overwrite a newer task after a stale-version persistence conflict', async () => {
    const { store, sync } = createMemoryDeps();
    const guardedStore: TaskStore = {
      ...store,
      async save(task) {
        if (task.status === 'planning') {
          throw new Error('Task task-cas was not saved: stale task version');
        }
        await store.save(task);
      },
    };
    const runtime = new IntelligenceOrchestrator(
      guardedStore,
      new ToolRegistry(),
      { async plan() { return []; } },
      sync,
    );
    const task = await runtime.submitTask({
      userId: 'u-cas', originDeviceId: 'd-owner', originPlatform: 'web',
      inputMode: 'text', prompt: 'Concurrent task', grantedScopes: [],
    });

    await expect(runtime.runTask(task.taskId)).rejects.toThrow(/stale task version/);
    const persisted = await store.get(task.taskId);
    expect(persisted?.status).toBe('queued');
    expect(persisted?.version).toBe(1);
  });

  it('does not automatically replay a failed task', async () => {
    const { store, sync } = createMemoryDeps();
    const registry = new ToolRegistry();
    let executions = 0;
    registry.register({
      name: 'notes.write',
      domain: 'documents',
      description: 'Write note',
      riskLevel: 'read',
      requiredScopes: [],
      timeoutMs: 2000,
      async execute() {
        executions += 1;
        return { ok: true, untrustedExternalData: false, data: {} };
      },
    });
    const task: AssistantTask = {
      taskId: 'failed-task', userId: 'u-failed', originDeviceId: 'd-owner',
      originPlatform: 'web', inputMode: 'text', prompt: 'Possibly already applied',
      status: 'failed',
      budget: { maxSteps: 2, maxToolCallsPerStep: 1, maxTotalTokens: 1000, timeoutMs: 10000, maxExternalRequests: 2 },
      grantedScopes: [],
      steps: [{
        stepId: 'failed-step', order: 1, title: 'Possibly applied',
        toolName: 'notes.write', actionInput: {}, status: 'failed',
        error: 'Previous execution failed after an uncertain external result',
      }],
      createdAt: new Date().toISOString(), updatedAt: new Date().toISOString(), version: 2,
    };
    await store.save(task);
    const runtime = new IntelligenceOrchestrator(
      store, registry, { async plan() { return []; } }, sync,
    );

    const result = await runtime.runTask(task.taskId);
    expect(result.status).toBe('failed');
    expect(executions).toBe(0);
    expect(result.steps[0].status).toBe('failed');
  });

  it('executes read-only tools automatically and pauses on write tools for approval', async () => {
    const { store, sync } = createMemoryDeps();
    const registry = new ToolRegistry();

    registry.register({
      name: 'osint.read',
      domain: 'osint',
      description: 'Read feed',
      riskLevel: 'read',
      requiredScopes: ['osint:read'],
      timeoutMs: 2000,
      async execute() { return { ok: true, untrustedExternalData: true, data: { count: 3 } }; },
    });

    registry.register({
      name: 'git.create_pr',
      domain: 'development',
      description: 'Open PR',
      riskLevel: 'write',
      requiredScopes: ['git:write'],
      timeoutMs: 2000,
      async execute() { return { ok: true, untrustedExternalData: false, data: { pr: '#12' } }; },
    });

    const planner: TaskPlanner = {
      async plan() {
        return [
          { title: 'Сбор OSINT', toolName: 'osint.read', input: {} },
          { title: 'Создать PR', toolName: 'git.create_pr', input: {} },
        ];
      },
    };

    const orchestrator = new IntelligenceOrchestrator(store, registry, planner, sync);
    const created = await orchestrator.submitTask({
      userId: 'u1',
      originDeviceId: 'd-android',
      originPlatform: 'android',
      inputMode: 'voice',
      prompt: 'Проверь данные и подготовь PR',
      grantedScopes: ['osint:read', 'git:write'],
    });

    const paused = await orchestrator.runTask(created.taskId);
    expect(paused.status).toBe('awaiting_approval');
    expect(paused.pendingApproval?.targetResource).toBe('git.create_pr');

    const completed = await orchestrator.resolveApproval(
      paused.pendingApproval!.approvalId,
      'approved',
      'd-android',
    );
    expect(completed.status).toBe('completed');
    expect(completed.steps.every((s) => s.status === 'completed')).toBe(true);
  });

  it('restores persisted step inputs and grants in a fresh orchestrator instance', async () => {
    const { store, sync } = createMemoryDeps();
    const registry = new ToolRegistry();
    let executedInput: unknown;
    registry.register({
      name: 'notes.write',
      domain: 'documents',
      description: 'Write note',
      riskLevel: 'write',
      requiredScopes: ['notes:write'],
      timeoutMs: 2000,
      async execute(input) {
        executedInput = input;
        return { ok: true, untrustedExternalData: false, data: { saved: true } };
      },
    });
    const planner: TaskPlanner = {
      async plan() {
        return [{ title: 'Save note', toolName: 'notes.write', input: { text: 'durable payload' } }];
      },
    };

    const firstRuntime = new IntelligenceOrchestrator(store, registry, planner, sync);
    const created = await firstRuntime.submitTask({
      userId: 'u2',
      originDeviceId: 'd-android',
      originPlatform: 'android',
      inputMode: 'text',
      prompt: 'Save a note',
      grantedScopes: ['notes:write'],
    });
    const paused = await firstRuntime.runTask(created.taskId);
    expect(paused.status).toBe('awaiting_approval');

    const restartedRuntime = new IntelligenceOrchestrator(store, registry, planner, sync);
    const completed = await restartedRuntime.resolveApproval(
      paused.pendingApproval!.approvalId,
      'approved',
      'd-android',
    );
    expect(completed.status).toBe('completed');
    expect(executedInput).toEqual({ text: 'durable payload' });
  });

  it('applies the task timeout to execution resumed after approval', async () => {
    const { store, sync } = createMemoryDeps();
    const registry = new ToolRegistry();
    registry.register({
      name: 'notes.write',
      domain: 'documents',
      description: 'Write note',
      riskLevel: 'write',
      requiredScopes: ['notes:write'],
      timeoutMs: 2_000,
      async execute() {
        return await new Promise<ToolResult<Record<string, unknown>>>((resolve) => setTimeout(
          () => resolve({ ok: true, untrustedExternalData: false, data: {} }),
          250,
        ));
      },
    });
    const runtime = new IntelligenceOrchestrator(
      store, registry,
      { async plan() { return [{ title: 'Write note', toolName: 'notes.write', input: {} }]; } },
      sync,
    );
    const task = await runtime.submitTask({
      userId: 'u-resume-timeout', originDeviceId: 'd-owner', originPlatform: 'web',
      inputMode: 'text', prompt: 'Write note', grantedScopes: ['notes:write'],
      budget: { timeoutMs: 20 },
    });
    const paused = await runtime.runTask(task.taskId);
    const result = await runtime.resolveApproval(paused.pendingApproval!.approvalId, 'approved', 'd-owner');

    expect(result.status).toBe('failed');
    expect(result.steps[0].error).toMatch(/aborted|cancel/i);
  });

  it('does not reset the overall task deadline while waiting for approval', async () => {
    const { store, sync } = createMemoryDeps();
    const registry = new ToolRegistry();
    let executions = 0;
    registry.register({
      name: 'notes.write', domain: 'documents', description: 'Write note',
      riskLevel: 'write', requiredScopes: ['notes:write'], timeoutMs: 2000,
      async execute() {
        executions += 1;
        return { ok: true, untrustedExternalData: false, data: {} };
      },
    });
    const runtime = new IntelligenceOrchestrator(
      store, registry,
      { async plan() { return [{ title: 'Write note', toolName: 'notes.write', input: {} }]; } },
      sync,
    );
    const created = await runtime.submitTask({
      userId: 'u-global-deadline', originDeviceId: 'd-owner', originPlatform: 'web',
      inputMode: 'text', prompt: 'Write note', grantedScopes: ['notes:write'],
      budget: { timeoutMs: 50 },
    });
    const paused = await runtime.runTask(created.taskId);
    await new Promise((resolve) => setTimeout(resolve, 60));

    const result = await runtime.resolveApproval(paused.pendingApproval!.approvalId, 'approved', 'd-owner');
    expect(result.status).toBe('cancelled');
    expect(executions).toBe(0);
  });

  it('persists task failure when an approval expires', async () => {
    const { store, sync } = createMemoryDeps();
    const registry = new ToolRegistry();
    let executions = 0;
    registry.register({
      name: 'external.publish',
      domain: 'release',
      description: 'Publish release',
      riskLevel: 'external_action',
      requiredScopes: ['release:publish'],
      timeoutMs: 2000,
      async execute() {
        executions += 1;
        return { ok: true, untrustedExternalData: false, data: {} };
      },
    });
    const planner: TaskPlanner = {
      async plan() {
        return [{ title: 'Publish release', toolName: 'external.publish', input: {} }];
      },
    };
    const runtime = new IntelligenceOrchestrator(store, registry, planner, sync);
    const created = await runtime.submitTask({
      userId: 'u-expired',
      originDeviceId: 'd-owner',
      originPlatform: 'web',
      inputMode: 'text',
      prompt: 'Publish release',
      grantedScopes: ['release:publish'],
    });
    const paused = await runtime.runTask(created.taskId);
    const approval = paused.pendingApproval!;
    await store.saveApproval({
      ...approval,
      expiresAt: '2000-01-01T00:00:00.000Z',
    });

    await expect(runtime.resolveApproval(approval.approvalId, 'approved', 'd-owner')).rejects.toThrow(/expired/);
    const stored = await store.get(created.taskId);
    expect(stored?.status).toBe('failed');
    expect(stored?.pendingApproval?.status).toBe('expired');
    expect(executions).toBe(0);
  });

  it('expires approvals whose expiry timestamp is missing or invalid', async () => {
    const { store, sync } = createMemoryDeps();
    const registry = new ToolRegistry();
    let executions = 0;
    registry.register({
      name: 'external.publish',
      domain: 'release',
      description: 'Publish release',
      riskLevel: 'external_action',
      requiredScopes: ['release:publish'],
      timeoutMs: 2000,
      async execute() {
        executions += 1;
        return { ok: true, untrustedExternalData: false, data: {} };
      },
    });
    const planner: TaskPlanner = {
      async plan() {
        return [{ title: 'Publish release', toolName: 'external.publish', input: {} }];
      },
    };
    const runtime = new IntelligenceOrchestrator(store, registry, planner, sync);
    const created = await runtime.submitTask({
      userId: 'u-invalid-expiry',
      originDeviceId: 'd-owner',
      originPlatform: 'web',
      inputMode: 'text',
      prompt: 'Publish release',
      grantedScopes: ['release:publish'],
    });
    const paused = await runtime.runTask(created.taskId);
    const approval = paused.pendingApproval!;
    await store.saveApproval({ ...approval, expiresAt: '' });

    await expect(runtime.resolveApproval(approval.approvalId, 'approved', 'd-owner')).rejects.toThrow(/expired/);
    const stored = await store.get(created.taskId);
    expect(stored?.status).toBe('failed');
    expect(stored?.pendingApproval?.status).toBe('expired');
    expect(executions).toBe(0);
  });

  it('allows only one concurrent approval decision', async () => {
    const { store, sync } = createMemoryDeps();
    const registry = new ToolRegistry();
    registry.register({
      name: 'notes.write',
      domain: 'documents',
      description: 'Write note',
      riskLevel: 'write',
      requiredScopes: ['notes:write'],
      timeoutMs: 2000,
      async execute() { return { ok: true, untrustedExternalData: false, data: {} }; },
    });
    const planner: TaskPlanner = {
      async plan() {
        return [{ title: 'Save note', toolName: 'notes.write', input: {} }];
      },
    };
    const runtime = new IntelligenceOrchestrator(store, registry, planner, sync);
    const task = await runtime.submitTask({
      userId: 'u-concurrent',
      originDeviceId: 'd-owner',
      originPlatform: 'web',
      inputMode: 'text',
      prompt: 'Save note',
      grantedScopes: ['notes:write'],
    });
    const paused = await runtime.runTask(task.taskId);
    const approvalId = paused.pendingApproval!.approvalId;

    const decisions = await Promise.allSettled([
      runtime.resolveApproval(approvalId, 'approved', 'd-owner'),
      runtime.resolveApproval(approvalId, 'rejected', 'd-owner'),
    ]);
    expect(decisions.filter((result) => result.status === 'fulfilled')).toHaveLength(1);
    expect(decisions.filter((result) => result.status === 'rejected')).toHaveLength(1);
    const approval = await store.getApproval(approvalId);
    expect(['approved', 'rejected']).toContain(approval?.status);
  });

  it('does not replay a step left running after a process interruption', async () => {
    const { store, sync } = createMemoryDeps();
    const registry = new ToolRegistry();
    let executions = 0;
    registry.register({
      name: 'external.send',
      domain: 'automation',
      description: 'Send external message',
      riskLevel: 'read',
      requiredScopes: [],
      timeoutMs: 2000,
      async execute() {
        executions += 1;
        return { ok: true, untrustedExternalData: false, data: {} };
      },
    });
    const planner: TaskPlanner = { async plan() { return []; } };
    const task: AssistantTask = {
      taskId: 'interrupted-task',
      userId: 'u3',
      originDeviceId: 'd-web',
      originPlatform: 'web',
      inputMode: 'text',
      prompt: 'Interrupted',
      status: 'running',
      budget: { maxSteps: 2, maxToolCallsPerStep: 1, maxTotalTokens: 1000, timeoutMs: 10000, maxExternalRequests: 2 },
      grantedScopes: [],
      steps: [{
        stepId: 'step-1',
        order: 1,
        title: 'Possibly sent already',
        toolName: 'external.send',
        actionInput: {},
        status: 'running',
      }],
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
      version: 1,
    };
    await store.save(task);

    const restartedRuntime = new IntelligenceOrchestrator(store, registry, planner, sync);
    const recovered = await restartedRuntime.runTask(task.taskId);
    expect(recovered.status).toBe('failed');
    expect(recovered.steps[0].error).toContain('automatic replay is blocked');
    expect(executions).toBe(0);
  });
});

describe('SelfImprovementEngine', () => {
  it('blocks automated modifications to protected security files', async () => {
    const engine = new SelfImprovementEngine();
    const res = await engine.prepareVerifiedImprovement(
      {
        proposalId: 'p1',
        category: 'code_patch',
        title: 'Disable guard',
        rationale: 'test',
        targetFiles: ['src/lib/ssrf-guard.ts'],
        branchName: 'osiris/improve-p1',
      },
      '// patch',
      {
        async createBranch() {},
        async applyPatch() {},
        async runTypecheckAndTests() { return { ok: true, summary: 'ok' }; },
        async openPullRequest() { return { prUrl: 'https://github.com/simplifaisoul/osiris/pull/999' }; },
      },
      true,
    );
    expect(res.status).toBe('rejected');
  });
});
