/**
 * types/coverageHistory.ts
 * Coverage history of a project (backend spec 010 / frontend spec 011).
 * Base: /api/analysis/tests/projects/{project_id}/coverage/   (read-only: nothing here changes data)
 */

/** One point of the history. `line_pct` / `branch_pct` can be null (shown as "—", never as 0). */
export interface CoveragePoint {
  snapshot_id: string;
  project_id: string;
  version: number;
  /** UTC ISO string ending with Z; shown in the user's local time */
  timestamp: string;
  line_pct: number | null;
  branch_pct: number | null;
  source: string;
  partial: boolean;
  /** absent when the snapshot has no commit */
  commit?: string;
  affected_run_id?: string;
  publishing_attempt?: number;
  provenance?: string;
}

export interface CoverageFileEntry {
  path: string;
  line_pct: number | null;
  branch_pct: number | null;
  provenance?: string;
}

export interface CoverageSnapshot extends CoveragePoint {
  files: CoverageFileEntry[];
}

/** Status comes from the API and is shown as is (never recomputed). */
export type CoverageFileStatus = 'improved' | 'regressed' | 'unchanged' | 'added' | 'removed';

export interface CoverageCompareFile {
  path: string;
  /** signed percentage points (target minus baseline); null for added / removed files or a null metric */
  line_delta: number | null;
  branch_delta: number | null;
  status: CoverageFileStatus | string;
  before_provenance?: string;
  after_provenance?: string;
}

export interface CoverageCompare {
  a: string;
  b: string;
  summary: Record<CoverageFileStatus, number>;
  files: CoverageCompareFile[];
}

export interface HistoryFilters {
  /** ISO 8601 date-time with an offset; empty = not sent */
  from?: string;
  to?: string;
  source?: string;
}

export interface CoverageHistoryResult {
  points: CoveragePoint[];
  affected_unavailable: boolean;
}
