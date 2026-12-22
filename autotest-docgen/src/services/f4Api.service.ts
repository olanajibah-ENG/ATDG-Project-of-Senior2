import apiClient from './apiClient';
import { toProblem } from './testsApi.service';

export interface F4Binding {
  project_id: string;
  binding_id: string | null;
  f4_enabled: boolean;
  signing_mode: string;
  signed_verified: boolean;
  secret_provisioned: boolean;
  current_secret_verified: boolean;
  previous_secret_expires_at: string | null;
  rollout_available: boolean;
  repository_url: string;
  tracked_branch: string;
  webhook_path: string;
  webhook_secret?: string;
}

export interface BindingUpdate {
  provision_webhook_secret?: boolean;
  rotate_webhook_secret?: boolean;
  retire_previous_secret?: boolean;
  f4_enabled?: boolean;
  github_token?: string;
}

interface Manifest {
  snapshot_id?: string | null;
  baseline_eligible: boolean;
}

interface F4Record {
  record_id?: string;
  unit_id?: string;
  level?: string;
  origin_version?: number;
  reason?: string;
  reason_detail?: string;
}

export interface F4Result {
  mode?: string;
  reason?: string;
  fallback_reasons?: string[];
  impact?: { affected_units?: string[]; direct_head_units?: string[]; removed_units?: string[] };
  selected_records?: F4Record[];
  history?: { run_id: string; mode: string; outcomes: { record_id: string; passed: number; failed: number; errors: number; skipped: number }[] }[];
  excluded_records?: F4Record[];
  selection_exclusions?: F4Record[];
  generation?: { candidates?: F4Record[]; generated_records?: F4Record[]; skipped_levels?: F4Record[] };
  coverage?: { totals?: { line_pct?: number | null; branch_pct?: number | null } } | null;
  snapshot?: { snapshot_id: string };
}

export interface F4Attempt {
  run_id: string;
  run_status: string;
  reason?: string;
  attempt_number: number;
  attempt_status: string;
  attempt_reason?: string;
  tracked_ref: string;
  head_commit: string;
  head_version: number | null;
  base_commit?: string | null;
  base_version?: number | null;
  attempt_started_at: string;
  recovery_deadline?: string | null;
  manifests: Manifest[];
  results?: F4Result[];
}

const bindingPath = (projectId: string) => `/api/upm/projects/${encodeURIComponent(projectId)}/github/connect/`;
const runsPath = (projectId: string) => `/api/analysis/tests/projects/${encodeURIComponent(projectId)}/affected-runs/`;

export const f4Api = {
  async getBinding(projectId: string): Promise<F4Binding | null> {
    try {
      return (await apiClient.get<F4Binding>(bindingPath(projectId))).data;
    } catch (error) {
      const problem = toProblem(error);
      if (problem.status === 404 && problem.code === 'binding_not_found') return null;
      throw problem;
    }
  },
  async updateBinding(projectId: string, update: BindingUpdate): Promise<F4Binding> {
    try {
      return (await apiClient.post<F4Binding>(bindingPath(projectId), update)).data;
    } catch (error) {
      throw toProblem(error);
    }
  },
  async listRuns(projectId: string): Promise<F4Attempt[]> {
    try {
      return (await apiClient.get<{ runs: F4Attempt[] }>(runsPath(projectId))).data.runs;
    } catch (error) {
      throw toProblem(error);
    }
  },
  async getRun(projectId: string, runId: string): Promise<F4Attempt[]> {
    try {
      return (await apiClient.get<{ attempts: F4Attempt[] }>(`${runsPath(projectId)}${encodeURIComponent(runId)}/`)).data.attempts;
    } catch (error) {
      throw toProblem(error);
    }
  },
};
