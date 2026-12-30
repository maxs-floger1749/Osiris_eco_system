import type { RiskLevel } from '../core/task-types';

export interface ExternalRequestBudget {
  /** Reserve one outbound request immediately before starting it. */
  tryConsume(): boolean;
  readonly used: number;
  readonly remaining: number;
}

export interface ToolContext {
  taskId: string;
  userId: string;
  deviceId: string;
  abortSignal: AbortSignal;
  grantedScopes: string[];
  /** Tools must call tryConsume() before every outbound HTTP/API request. */
  externalRequestBudget: ExternalRequestBudget;
}

export type ToolResult<T> =
  | { ok: true; untrustedExternalData: boolean; data: T }
  | {
      ok: false;
      untrustedExternalData: boolean;
      errorCode: string;
      errorMessage: string;
    };

export interface ToolContract<TIn = unknown, TOut = unknown> {
  name: string;
  domain: string;
  description: string;
  riskLevel: RiskLevel;
  requiredScopes: string[];
  timeoutMs: number;
  execute(input: TIn, context: ToolContext): Promise<ToolResult<TOut>>;
}
