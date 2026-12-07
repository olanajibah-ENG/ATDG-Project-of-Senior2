import { API_ENDPOINTS } from '../config/api.config';
import apiClient from './apiClient';

export type QuotaNumber = number | string;
export const quotaDimensions = ['requests', 'input_tokens', 'output_tokens'] as const;
export type QuotaDimension = (typeof quotaDimensions)[number];
type QuotaAmounts = Record<QuotaDimension, QuotaNumber | null>;

export interface QuotaSnapshot {
  owner: string;
  window: { type: 'day'; resets_at: string };
  effective_policy: { source: string; policy_id: QuotaNumber } | null;
  limits: QuotaAmounts;
  used: QuotaAmounts;
  remaining: QuotaAmounts;
}

export type QuotaScope = 'global' | 'user' | 'role';
export type QuotaLimits = Record<`max_${QuotaDimension}`, QuotaNumber | null>;
interface PolicyValues extends QuotaLimits {
  scope_type: QuotaScope;
  scope_value: string | null;
  active: boolean;
}
export interface QuotaPolicy extends PolicyValues {
  id: QuotaNumber;
}
export interface QuotaAudit {
  id: QuotaNumber;
  policy_id: QuotaNumber;
  actor_id: QuotaNumber;
  created_at: string;
  action: 'create' | 'update' | 'disable';
  before: PolicyValues | null;
  after: PolicyValues;
}

// Keep large integer tokens exact without changing JSON strings or normal counts.
function parseQuotaJson(data: unknown): unknown {
  if (typeof data !== 'string' || !data.trim()) return data;
  try {
    return JSON.parse(data.replace(
      /"(?:\\[\s\S]|[^"\\])*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/g,
      (token) => !token.startsWith('"') && /^-?\d+$/.test(token) && !Number.isSafeInteger(Number(token))
        ? JSON.stringify(token) : token,
    ));
  } catch {
    return data;
  }
}

export const quotaResponseConfig = { transformResponse: [parseQuotaJson] };

export const quotaApi = {
  async me(signal: AbortSignal) {
    const response = await apiClient.get<QuotaSnapshot>(API_ENDPOINTS.quota.me(), { ...quotaResponseConfig, signal });
    return response.data;
  },
  async policies(signal?: AbortSignal) {
    const response = await apiClient.get<{ policies: QuotaPolicy[]; audit: QuotaAudit[] }>(
      API_ENDPOINTS.quota.policies(), { ...quotaResponseConfig, signal },
    );
    return response.data;
  },
  async create(payload: QuotaLimits & { scope_type: QuotaScope; scope_value: string | null }) {
    await apiClient.post(API_ENDPOINTS.quota.policies(), payload);
  },
  async update(id: QuotaNumber, limits: QuotaLimits) {
    await apiClient.put(API_ENDPOINTS.quota.policy(id), limits);
  },
  async disable(id: QuotaNumber) {
    await apiClient.delete(API_ENDPOINTS.quota.policy(id));
  },
};
