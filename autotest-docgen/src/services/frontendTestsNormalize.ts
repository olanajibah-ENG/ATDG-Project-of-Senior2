/**
 * services/frontendTestsNormalize.ts
 * Turns whatever the back end sends into the types of types/frontendTests.ts.
 * Defensive on purpose: the F6 hand-off marks several shapes (A) = assumption, so a missing or
 * slightly different field gives a default instead of a crash.
 */
import type {
  CreateRunResult, FtArtifact, FtCheck, FtField, FtForm, FtPage, FtStepResult, Page, ProjectGroup,
  RunDetail, RunListItem, RunSummary, ScenarioStep,
} from '../types/frontendTests';
import { isTerminal } from '../types/frontendTests';
import { fromBackendStep } from './frontendTestsUtils';

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => !!v && typeof v === 'object' && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === 'string' ? v : null);
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);

export const normalizeSummary = (raw: unknown): RunSummary | null => {
  if (!isObj(raw)) return null;
  const out: RunSummary = {};
  for (const key of ['pages', 'checks_total', 'steps_total', 'forms', 'passed', 'failed', 'skipped'] as const) {
    const n = num(raw[key]);
    if (n !== null) out[key] = n;
  }
  // observe (A): "forms" may arrive as a list or as forms_count
  if (out.forms === undefined) {
    if (Array.isArray(raw.forms)) out.forms = raw.forms.length;
    else if (num(raw.forms_count) !== null) out.forms = num(raw.forms_count) as number;
  }
  return out;
};

/**
 * The real back end sends no `summary`: it is derived here from the report itself.
 * smoke -> pages + checks of every page; scenario -> the step results (one per step and viewport).
 * A run that is still queued/running has no results yet (its `steps` are the submitted steps), so no summary.
 */
const deriveSummary = (r: Obj): RunSummary | null => {
  const status = str(r.status) ?? '';
  if (status === 'queued' || status === 'running') return null;
  const mode = str(r.mode) ?? 'smoke';
  const out: RunSummary = {};
  if (mode === 'scenario') {
    const results = arr(r.steps).filter((s): s is Obj => isObj(s) && typeof s.status === 'string');
    if (results.length === 0) return null;
    out.steps_total = results.length;
    out.passed = results.filter((s) => s.status === 'passed').length;
    out.failed = results.filter((s) => s.status === 'failed').length;
    out.skipped = results.filter((s) => s.status === 'skipped').length;
    return out;
  }
  const pages = arr(r.pages).filter(isObj);
  if (pages.length === 0) return null;
  const checks = pages.flatMap((p) => arr(p.checks).filter(isObj));
  out.pages = pages.length;
  out.checks_total = checks.length;
  out.passed = checks.filter((c) => c.status === 'passed').length;
  out.failed = checks.filter((c) => c.status === 'failed').length;
  out.skipped = checks.filter((c) => c.status === 'skipped').length;
  return out;
};

export const normalizeRunListItem = (raw: unknown): RunListItem | null => {
  if (!isObj(raw) || typeof raw.run_id !== 'string') return null;
  return {
    run_id: raw.run_id,
    status: str(raw.status) ?? 'queued',
    mode: str(raw.mode) ?? 'smoke',
    target_url: str(raw.target_url) ?? '',
    created_at: str(raw.created_at),
    finished_at: str(raw.finished_at),
    summary: isObj(raw.summary) ? normalizeSummary(raw.summary) : deriveSummary(raw),
  };
};

const normalizeCheck = (raw: unknown): FtCheck | null =>
  isObj(raw) && typeof raw.name === 'string' ? { name: raw.name, status: str(raw.status) ?? 'skipped', message: str(raw.message) } : null;

const normalizePage = (raw: unknown): FtPage | null => {
  if (!isObj(raw)) return null;
  return {
    url: str(raw.url) ?? '',
    viewport: str(raw.viewport) ?? '',
    http_status: num(raw.http_status),
    load_ms: num(raw.load_ms),
    screenshot_artifact_id: str(raw.screenshot_artifact_id),
    checks: arr(raw.checks).map(normalizeCheck).filter((c): c is FtCheck => c !== null),
  };
};

const normalizeStepResult = (raw: unknown, i: number): FtStepResult | null => {
  if (!isObj(raw)) return null;
  return {
    index: num(raw.index) ?? i,
    action: str(raw.action) ?? '',
    status: str(raw.status) ?? 'skipped',
    duration_ms: num(raw.duration_ms),
    message: str(raw.message),
    screenshot_artifact_id: str(raw.screenshot_artifact_id),
    viewport: str(raw.viewport),
  };
};

const normalizeArtifact = (raw: unknown): FtArtifact | null =>
  isObj(raw) && typeof raw.id === 'string'
    ? {
        id: raw.id,
        type: str(raw.type) ?? 'screenshot',
        viewport: str(raw.viewport),
        page_url: str(raw.page_url),
        content_type: str(raw.content_type) ?? '',
        size_bytes: num(raw.size_bytes) ?? 0,
      }
    : null;

const normalizeField = (raw: unknown): FtField | null =>
  isObj(raw)
    ? {
        field_id: str(raw.field_id) ?? '',
        label: str(raw.label) ?? '',
        type: str(raw.type) ?? 'text',
        required: raw.required === true,
        skipped: raw.skipped === true,
        skip_reason: str(raw.skip_reason),
      }
    : null;

const normalizeForm = (raw: unknown): FtForm | null =>
  isObj(raw)
    ? {
        form_id: str(raw.form_id) ?? '',
        action: str(raw.action) ?? '',
        same_origin: raw.same_origin !== false,
        fields: arr(raw.fields).map(normalizeField).filter((f): f is FtField => f !== null),
      }
    : null;

export const normalizeRunDetail = (raw: unknown, fallbackProjectId = ''): RunDetail => {
  const r = isObj(raw) ? raw : {};
  const base = normalizeRunListItem({ ...r, run_id: typeof r.run_id === 'string' ? r.run_id : '' });
  const ai = isObj(r.ai_values) ? r.ai_values : null;
  const err = isObj(r.error) ? r.error : null;
  const pages = arr(r.pages).map(normalizePage).filter((p): p is FtPage => p !== null);
  // Older responses may put submitted steps in the same field as step results.
  const steps = arr(r.steps).filter((s) => isObj(s) && typeof s.status === 'string').map(normalizeStepResult).filter((s): s is FtStepResult => s !== null);
  const config = isObj(r.configuration) ? r.configuration : {};
  const viewports = arr(r.scenario_viewports ?? r.viewports ?? config.viewports).filter((v): v is string => typeof v === 'string');
  const derivedViewports = [...new Set([...pages.map((p) => p.viewport), ...steps.map((s) => s.viewport ?? '')].filter(Boolean))];
  return {
    run_id: base?.run_id ?? '',
    status: base?.status ?? 'queued',
    mode: base?.mode ?? 'smoke',
    target_url: base?.target_url ?? '',
    created_at: base?.created_at ?? null,
    finished_at: base?.finished_at ?? null,
    summary: base?.summary ?? null,
    project_id: str(r.project_id) ?? fallbackProjectId,
    scenario_steps: arr(r.scenario_steps).filter(isObj).map(fromBackendStep),
    allow_submit: r.allow_submit === true,
    crawl_depth: num(r.crawl_depth) ?? num(config.crawl_depth),
    viewports: viewports.length > 0 ? viewports : derivedViewports,
    started_at: str(r.started_at),
    pages,
    steps,
    artifacts: arr(r.artifacts).map(normalizeArtifact).filter((a): a is FtArtifact => a !== null),
    artifacts_expired: r.artifacts_expired === true,
    error: err ? { code: str(err.code) ?? 'error', message: str(err.message) ?? '' } : null,
    forms: arr(r.forms).map(normalizeForm).filter((f): f is FtForm => f !== null),
    suggested_steps: arr(r.suggested_steps).filter(isObj) as unknown as ScenarioStep[],
    ai_values: ai ? { status: str(ai.status) ?? 'unknown', calls: num(ai.calls) ?? undefined } : null,
  };
};

export const normalizeProjectGroup = (raw: unknown): ProjectGroup | null => {
  if (!isObj(raw) || (typeof raw.project_id !== 'string' && typeof raw.project_id !== 'number')) return null;
  return {
    project_id: String(raw.project_id),
    project_name: str(raw.project_name) ?? String(raw.project_id),
    run_count: num(raw.run_count) ?? 0,
    latest_status: str(raw.latest_status) ?? 'queued',
    last_target_url: str(raw.last_target_url) ?? '',
    last_run_at: str(raw.last_run_at),
  };
};

export const normalizePageOf = <T>(raw: unknown, fn: (x: unknown) => T | null): Page<T> => {
  const o = isObj(raw) ? raw : {};
  const list = Array.isArray(raw) ? raw : arr(o.items ?? o.results ?? o.runs);
  return {
    items: list.map(fn).filter((x): x is T => x !== null),
    next_cursor: str(o.next_cursor),
  };
};

/**
 * POST answer: 202 {run_id, status, links} for every mode, but observe may answer 200 with the finished
 * report (hand-off page 12). When the body already is a finished report it is kept as `report`.
 */
export const normalizeCreate = (raw: unknown, projectId: string): CreateRunResult => {
  const o = isObj(raw) ? raw : {};
  // the real POST answers 202 with the queued run (its `steps` are the submitted ones), so only a terminal body counts as a report
  const hasReport = isTerminal(str(o.status) ?? '');
  return {
    run_id: str(o.run_id) ?? '',
    status: str(o.status) ?? 'queued',
    report: hasReport && typeof o.run_id === 'string' ? normalizeRunDetail(o, projectId) : null,
  };
};
