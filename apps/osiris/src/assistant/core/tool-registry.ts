import type { ToolContract, ToolContext, ToolResult } from '../tools/tool-contract';

export class ToolRegistry {
  private readonly tools = new Map<string, ToolContract<any, any>>();

  register<TIn, TOut>(tool: ToolContract<TIn, TOut>): void {
    if (this.tools.has(tool.name)) {
      throw new Error(`Tool already registered: ${tool.name}`);
    }
    if (!Number.isFinite(tool.timeoutMs) || tool.timeoutMs <= 0) {
      throw new Error(`Tool timeout must be a positive finite number: ${tool.name}`);
    }
    this.tools.set(tool.name, tool);
  }

  get(name: string): ToolContract<any, any> | undefined {
    return this.tools.get(name);
  }

  list(): Array<Pick<ToolContract<any, any>, 'name' | 'domain' | 'description' | 'riskLevel' | 'requiredScopes'>> {
    return Array.from(this.tools.values()).map(({ name, domain, description, riskLevel, requiredScopes }) => ({
      name,
      domain,
      description,
      riskLevel,
      requiredScopes,
    }));
  }

  hasRequiredScopes(tool: ToolContract<any, any>, grantedScopes: string[]): boolean {
    const granted = new Set(grantedScopes);
    return tool.requiredScopes.every((scope) => granted.has(scope));
  }

  async executeWithTimeout<TIn, TOut>(
    name: string,
    input: TIn,
    ctx: ToolContext,
  ): Promise<ToolResult<TOut>> {
    const tool = this.tools.get(name);
    if (!tool) {
      return {
        ok: false,
        untrustedExternalData: false,
        errorCode: 'TOOL_NOT_FOUND',
        errorMessage: `Unknown tool: ${name}`,
      };
    }

    if (!this.hasRequiredScopes(tool, ctx.grantedScopes)) {
      return {
        ok: false,
        untrustedExternalData: false,
        errorCode: 'INSUFFICIENT_SCOPE',
        errorMessage: `Missing required scopes for ${name}`,
      };
    }

    if (ctx.abortSignal.aborted) {
      return {
        ok: false,
        untrustedExternalData: false,
        errorCode: 'TOOL_ABORTED',
        errorMessage: `Tool execution cancelled before start: ${name}`,
      };
    }

    const controller = new AbortController();
    const onParentAbort = () => controller.abort();
    ctx.abortSignal.addEventListener('abort', onParentAbort, { once: true });

    let timeoutHandle: ReturnType<typeof setTimeout> | undefined;
    let timedOut = false;
    let rejectOnAbort: ((reason?: unknown) => void) | undefined;
    const abortPromise = new Promise<never>((_, reject) => {
      rejectOnAbort = reject;
    });
    const onAbort = () => rejectOnAbort?.(new Error('Tool execution aborted'));
    controller.signal.addEventListener('abort', onAbort, { once: true });

    const timeoutPromise = new Promise<never>((_, reject) => {
      timeoutHandle = setTimeout(() => {
        timedOut = true;
        controller.abort();
        reject(new Error(`Tool timed out after ${tool.timeoutMs}ms`));
      }, tool.timeoutMs);
    });

    try {
      const execution = Promise.resolve().then(() =>
        tool.execute(input, { ...ctx, abortSignal: controller.signal }),
      );
      return await Promise.race([execution, timeoutPromise, abortPromise]) as ToolResult<TOut>;
    } catch (err) {
      return {
        ok: false,
        untrustedExternalData: false,
        errorCode: timedOut ? 'TOOL_TIMEOUT' : controller.signal.aborted ? 'TOOL_ABORTED' : 'TOOL_EXECUTION_ERROR',
        errorMessage: err instanceof Error ? err.message : String(err),
      };
    } finally {
      if (timeoutHandle) clearTimeout(timeoutHandle);
      controller.signal.removeEventListener('abort', onAbort);
      ctx.abortSignal.removeEventListener('abort', onParentAbort);
    }
  }
}
