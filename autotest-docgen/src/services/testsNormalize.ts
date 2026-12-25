/**
 * services/testsNormalize.ts
 * ---------------------------------------------------------------------------
 * Turns what the back-end really sends (per the S1-S3 report) into the shapes the UI uses.
 * Every function ALSO accepts the shapes of the first approved plan, so the UI works with either.
 *
 *   progress  : number 0-100            (new)  | { total, done, by_status }  (old)
 *   records   : { total, planned, ... } counts on the job (new)
 *   plan      : { summary, units[qualname,tiers..], integration_groups[], skipped[item,kind,reason,detail] }  (new)
 *               { units[id,file,kind], skipped[path,reason], work_items_count }                               (old)
 *   records[] : { count, next, status_counts, results[record_id,tier,target,status,reason] }                  (new)
 *               { items[...], total }                                                                          (old)
 *
 * Pure functions, no network: easy to test.
 */
import type {
  CoverageResponse,
  CreateJobResponse,
  JobDetail,
  JobFile,
  JobProgress,
  PlanGroup,
  PlanResponse,
  PlanSkipped,
  PlanUnit,
  RecordDetail,
  RecordStatus,
  RecordsResponse,
  SubsetRun,
  TestLevel,
  TestRecord,
} from '../types/tests';

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => !!v && typeof v === 'object' && !Array.isArray(v);
const num = (v: unknown, d = 0): number => (typeof v === 'number' && Number.isFinite(v) ? v : d);
const str = (v: unknown): string | undefined => (typeof v === 'string' ? v : undefined);
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const LEVELS: TestLevel[] = ['unit', 'edge', 'integration'];
const asLevel = (v: unknown): TestLevel | null => (LEVELS as unknown[]).includes(v) ? (v as TestLevel) : null;

// ── POST /jobs/ ─────────────────────────────────────────────────────────────
export function normalizeCreate(raw: unknown, req: { project_id: string; version_number?: number }): CreateJobResponse {
  const r = isObj(raw) ? raw : {};
  return {
    job_id: String(r.job_id ?? r.id ?? ''),
    status: (str(r.status) ?? 'queued') as CreateJobResponse['status'],
    project_id: str(r.project_id) ?? req.project_id,
    version_number: num(r.version_number, req.version_number ?? 0),
  };
}

// ── GET /jobs/{id}/ ─────────────────────────────────────────────────────────
const FILE_COUNT_KEYS = ['units', 'skipped', 'ready', 'test_failed', 'generation_failed', 'environment_error'];

function normalizeFile(raw: unknown): JobFile | null {
  if (!isObj(raw) || typeof raw.path !== 'string') return null;
  const counts: Record<string, number> = {};
  FILE_COUNT_KEYS.forEach((k) => {
    if (typeof raw[k] === 'number') counts[k] = raw[k] as number;
  });
  return {
    path: raw.path,
    status: (str(raw.status) ?? 'pending') as JobFile['status'],
    levels: isObj(raw.levels) ? (raw.levels as JobFile['levels']) : undefined,
    reason: str(raw.reason) ?? null,
    counts: Object.keys(counts).length ? counts : undefined,
  };
}

/** Builds the old-style progress object from the job's `records` counters. */
function progressFromRecords(records: Obj): JobProgress {
  const total = num(records.total);
  const by: Partial<Record<RecordStatus, number>> = {};
  (['ready', 'test_failed', 'generation_failed', 'environment_error', 'skipped'] as RecordStatus[]).forEach((k) => {
    const n = num(records[k]);
    if (n > 0) by[k] = n;
  });
  // planned / generated = not finished yet
  const pending = total - Object.values(by).reduce((a, b) => a + (b ?? 0), 0);
  if (pending > 0) by.pending = pending;
  return { total, done: total - Math.max(0, pending), by_status: by };
}

export function normalizeJob(raw: unknown, fallback: { project_id?: string; version_number?: number } = {}): JobDetail {
  const r = isObj(raw) ? raw : {};
  let progress: JobProgress = { total: 0, done: 0, by_status: {} };
  let percent: number | undefined;
  if (isObj(r.progress)) {
    const p = r.progress;
    progress = { total: num(p.total), done: num(p.done), repaired: typeof p.repaired === 'number' ? p.repaired : undefined, by_status: isObj(p.by_status) ? (p.by_status as JobProgress['by_status']) : {} };
  } else {
    if (typeof r.progress === 'number') percent = Math.max(0, Math.min(100, r.progress));
    if (isObj(r.records)) progress = progressFromRecords(r.records);
  }
  return {
    job_id: String(r.job_id ?? r.id ?? ''),
    project_id: str(r.project_id) ?? fallback.project_id ?? '',
    version_number: num(r.version_number, fallback.version_number ?? 0),
    status: (str(r.status) ?? 'pending') as JobDetail['status'],
    stage: str(r.stage) ?? null,
    progress,
    percent,
    files: arr(r.files).map(normalizeFile).filter((f): f is JobFile => f !== null),
    error: (r.error ?? null) as JobDetail['error'],
    updated_at: str(r.updated_at) ?? null,
    llm_calls: typeof r.llm_requests === 'number' ? r.llm_requests : typeof r.llm_calls === 'number' ? r.llm_calls : undefined,
    tokens: isObj(r.tokens) ? (r.tokens as JobDetail['tokens']) : undefined,
    repairs: isObj(r.repairs) ? (r.repairs as JobDetail['repairs']) : undefined,
    notices: arr(r.notices).filter((x): x is string => typeof x === 'string'),
    coverage_totals: isObj(r.coverage) ? (r.coverage as JobDetail['coverage_totals']) : null,
  };
}

// ── GET /jobs/{id}/plan/ ────────────────────────────────────────────────────
export function normalizePlan(raw: unknown): PlanResponse {
  const r = isObj(raw) ? raw : {};
  const units: PlanUnit[] = arr(r.units).flatMap((u): PlanUnit[] => {
    if (!isObj(u)) return [];
    const id = str(u.unit_id) ?? str(u.id);
    if (!id) return [];
    const lines = arr(u.lines);
    return [
      {
        id,
        file: str(u.file) ?? '',
        kind: str(u.kind) ?? 'unit',
        qualname: str(u.qualname),
        lines: lines.length === 2 ? [num(lines[0]), num(lines[1])] : undefined,
        tiers: arr(u.tiers).map(asLevel).filter((x): x is TestLevel => x !== null),
        branches: typeof u.branches === 'number' ? u.branches : undefined,
        raises: arr(u.raises).filter((x): x is string => typeof x === 'string'),
      },
    ];
  });

  const skipped: PlanSkipped[] = arr(r.skipped).flatMap((s): PlanSkipped[] => {
    if (!isObj(s)) return [];
    // unit-level skips carry `unit` ("file.py::Class.method"); file-level ones only `path`
    const path = str(s.item) ?? str(s.unit) ?? str(s.path);
    if (!path) return [];
    return [{ path, reason: str(s.reason) ?? 'unknown', kind: str(s.kind), detail: str(s.detail) }];
  });

  const groups: PlanGroup[] = arr(r.integration_groups).flatMap((g): PlanGroup[] => {
    if (!isObj(g) || typeof g.group_id !== 'string') return [];
    return [
      {
        group_id: g.group_id,
        entry: str(g.entry_unit_id) ?? str(g.entry) ?? '',
        members: arr(g.member_unit_ids ?? g.members).filter((x): x is string => typeof x === 'string'),
        depth: typeof g.depth === 'number' ? g.depth : undefined,
        size: typeof g.size === 'number' ? g.size : undefined,
        mock: arr(g.mock).map((m) => (isObj(m) ? str(m.target) : str(m))).filter((x): x is string => !!x),
        note: str(g.note),
      },
    ];
  });

  const summary = isObj(r.summary) ? r.summary : {};
  const planned = isObj(summary.records_planned) ? (summary.records_planned as Partial<Record<TestLevel, number>>) : undefined;
  const fromPlanned = planned ? Object.values(planned).reduce((a, b) => a + (b ?? 0), 0) : undefined;

  return {
    units,
    skipped,
    work_items_count: typeof r.work_items_count === 'number' ? r.work_items_count : fromPlanned ?? units.length,
    integration_groups: groups.length ? groups : undefined,
    records_planned: planned,
  };
}

// ── GET /jobs/{id}/records/ ─────────────────────────────────────────────────
export function normalizeRecords(raw: unknown): RecordsResponse {
  const r = isObj(raw) ? raw : {};
  const list = arr(r.results ?? r.items);
  const items: TestRecord[] = list.flatMap((x): TestRecord[] => {
    if (!isObj(x)) return [];
    const id = str(x.record_id) ?? str(x.id);
    if (!id) return [];
    return [
      {
        id,
        file: str(x.file) ?? '',
        unit_id: str(x.target) ?? str(x.unit_id) ?? id,
        level: asLevel(x.tier ?? x.level),
        status: (str(x.status) ?? 'pending') as RecordStatus,
        reason_code: str(x.reason) ?? str(x.reason_code) ?? null,
        test_path: str(x.test_path) ?? null,
        executed: typeof x.executed === 'boolean' ? x.executed : undefined,
        attempts_used: typeof x.attempts_used === 'number' ? x.attempts_used : undefined,
        ...(typeof x.group_id === 'string' ? {
          group_id: x.group_id,
          entry_unit_id: str(x.entry_unit_id),
          member_unit_ids: arr(x.member_unit_ids).filter((m): m is string => typeof m === 'string'),
          covered_unit_ids: arr(x.covered_unit_ids).filter((m): m is string => typeof m === 'string'),
        } : {}),
      },
    ];
  });
  return {
    items,
    total: num(r.count ?? r.total, items.length),
    status_counts: isObj(r.status_counts) ? (r.status_counts as Record<string, number>) : undefined,
  };
}

// ── GET /jobs/{id}/coverage/ ────────────────────────────────────────────────
/** Real shape: { available, totals{line_pct,branch_pct}, files[{file,line_pct,branch_pct,missing_lines}], scope }. */
export function normalizeCoverage(raw: unknown): CoverageResponse {
  const r = isObj(raw) ? raw : {};
  if (r.available === false) {
    return { available: false, reason: str(r.reason), line_percent: 0, branch_percent: 0, files: [] };
  }
  const totals = isObj(r.totals) ? r.totals : {};
  return {
    available: true,
    scope: str(r.scope),
    line_percent: num(totals.line_pct, num(r.line_percent)),
    branch_percent: num(totals.branch_pct, num(r.branch_percent)),
    files: arr(r.files).flatMap((f): CoverageResponse['files'] => {
      if (!isObj(f)) return [];
      const path = str(f.file) ?? str(f.path);
      if (!path) return [];
      return [{
        path,
        line_percent: num(f.line_pct, num(f.line_percent)),
        branch_percent: num(f.branch_pct, num(f.branch_percent)),
        missing_lines: arr(f.missing_lines).filter((x): x is number => typeof x === 'number'),
      }];
    }),
  };
}

// ── GET /jobs/{id}/records/{record_id}/ ─────────────────────────────────────
export function normalizeRecordDetail(raw: unknown): RecordDetail {
  const r = isObj(raw) ? raw : {};
  const base = normalizeRecords({ items: [r] }).items[0];
  const run = isObj(r.run) ? r.run : null;
  return {
    ...(base ?? { id: '', file: '', unit_id: '', level: null, status: 'pending' as RecordStatus, reason_code: null, test_path: null }),
    executed: typeof r.executed === 'boolean' ? r.executed : undefined,
    attempts_used: typeof r.attempts_used === 'number' ? r.attempts_used : undefined,
    reason_detail: str(r.reason_detail) ?? null,
    attempts: arr(r.attempts).filter(isObj) as RecordDetail['attempts'],
    explanation: isObj(r.explanation) ? (r.explanation as RecordDetail['explanation']) : str(r.explanation) ?? null,
    test_code: str(r.test_code) ?? null,
    notice: str(r.notice),
    run: run
      ? { run_id: str(run.run_id), exit_code: typeof run.exit_code === 'number' ? run.exit_code : null, duration_s: typeof run.duration_s === 'number' ? run.duration_s : null, output: str(run.output) ?? null }
      : null,
    model: str(r.model) ?? null,
  };
}

// ── POST /jobs/{id}/cancel/ ─────────────────────────────────────────────────
export function normalizeCancel(raw: unknown, jobId: string): { job_id: string; status: string; cancel_requested_at?: string } {
  const r = isObj(raw) ? raw : {};
  return { job_id: str(r.job_id) ?? jobId, status: str(r.status) ?? 'running', cancel_requested_at: str(r.cancel_requested_at) };
}

// ── POST|GET /jobs/{id}/runs/ ───────────────────────────────────────────────
export function normalizeSubsetRun(raw: unknown): SubsetRun {
  const r = isObj(raw) ? raw : {};
  const res = isObj(r.results) ? r.results : null;
  const err = isObj(r.error) ? r.error : null;
  return {
    run_id: String(r.run_id ?? ''),
    mode: str(r.mode) ?? 'subset',
    record_ids: arr(r.record_ids).filter((x): x is string => typeof x === 'string'),
    status: str(r.status) ?? 'queued',
    results: res
      ? {
          records: arr(res.records).filter(isObj).map((x) => ({
            record_id: String(x.record_id ?? ''),
            test_sha256: String(x.test_sha256 ?? ''),
            passed: num(x.passed), failed: num(x.failed), errors: num(x.errors), skipped: num(x.skipped),
          })),
        }
      : null,
    error: err ? { code: str(err.code) ?? 'error', message: str(err.message) ?? '' } : null,
  };
}