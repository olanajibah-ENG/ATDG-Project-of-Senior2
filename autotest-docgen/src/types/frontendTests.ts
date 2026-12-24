/**
 * types/frontendTests.ts
 * ---------------------------------------------------------------------------
 * Types for Feature 6 (frontend testing of a live website), following
 * "F6 Frontend Developer Handoff". Shapes marked (A) in that document are
 * assumptions: the normalizers in services/frontendTestsNormalize.ts accept
 * them loosely, so a small difference does not break the screens.
 */

export type RunMode = 'smoke' | 'scenario' | 'observe';
/** The real back end only knows smoke and scenario (observe was replaced by AI step suggestions), so the UI offers these two. */
export const RUN_MODES: RunMode[] = ['smoke', 'scenario'];

export type RunStatus = 'queued' | 'running' | 'completed' | 'completed_with_issues' | 'failed' | 'environment_error';
export const RUN_STATUSES: RunStatus[] = ['queued', 'running', 'completed', 'completed_with_issues', 'failed', 'environment_error'];

/** Polling stops on these. */
export const TERMINAL_STATUSES: readonly string[] = ['completed', 'completed_with_issues', 'failed', 'environment_error'];
export const isTerminal = (status: string): boolean => TERMINAL_STATUSES.includes(status);

export type Viewport = 'desktop' | 'mobile';
export const VIEWPORTS: Viewport[] = ['desktop', 'mobile'];

export type CheckStatus = 'passed' | 'failed' | 'skipped';

// ── scenario steps ──────────────────────────────────────────────────────────
export const ACTIONS = [
  'goto', 'click', 'fill', 'select', 'check', 'press',
  'wait_for', 'expect_visible', 'expect_text', 'expect_url', 'screenshot',
] as const;
export type ActionName = (typeof ACTIONS)[number];

export const TARGET_TYPES = ['role', 'label', 'text', 'test-id', 'css'] as const;
export type TargetType = (typeof TARGET_TYPES)[number];

export const WAIT_STATES = ['visible', 'hidden', 'attached'] as const;
export type WaitState = (typeof WAIT_STATES)[number];

export interface StepTarget {
  type: TargetType;
  value: string;
  /** only with type "role" */
  name?: string;
}

/** One step as it is sent to / received from the back end. */
export interface ScenarioStep {
  action: ActionName | string;
  url?: string;
  target?: StepTarget;
  value?: string;
  checked?: boolean;
  key?: string;
  state?: string;
  timeout_ms?: number;
  text?: string;
  contains?: string;
  name?: string;
}

export interface SecretInput {
  name: string;
  type: 'password';
  value: string;
}

// ── report pieces ───────────────────────────────────────────────────────────
export interface FtCheck {
  name: string;
  status: CheckStatus | string;
  message: string | null;
}

export interface FtPage {
  url: string;
  viewport: string;
  http_status: number | null;
  load_ms: number | null;
  screenshot_artifact_id: string | null;
  checks: FtCheck[];
}

export interface FtStepResult {
  /** zero-based: show index + 1 */
  index: number;
  action: string;
  status: CheckStatus | string;
  duration_ms: number | null;
  message: string | null;
  screenshot_artifact_id: string | null;
  /** scenario runs repeat every step once per viewport (same index) */
  viewport?: string | null;
}

export interface FtArtifact {
  id: string;
  type: 'screenshot' | 'trace' | string;
  viewport?: string | null;
  page_url?: string | null;
  content_type: string;
  size_bytes: number;
}

export interface FtField {
  field_id: string;
  label: string;
  type: string;
  required?: boolean;
  skipped?: boolean;
  skip_reason?: string | null;
}

export interface FtForm {
  form_id: string;
  action: string;
  same_origin: boolean;
  fields: FtField[];
}

export interface AiValuesInfo {
  /** done | fallback_heuristics | skipped_budget | not_requested (A) */
  status: string;
  calls?: number;
}

/** summary depends on the mode (A for scenario / observe): every numeric key is kept. */
export interface RunSummary {
  pages?: number;
  checks_total?: number;
  steps_total?: number;
  forms?: number;
  passed?: number;
  failed?: number;
  skipped?: number;
}

export interface RunError {
  code: string;
  message: string;
}

export interface RunListItem {
  run_id: string;
  status: RunStatus | string;
  mode: RunMode | string;
  target_url: string;
  created_at: string | null;
  finished_at: string | null;
  summary: RunSummary | null;
}

export interface RunDetail extends RunListItem {
  project_id: string;
  scenario_steps?: ScenarioStep[];
  allow_submit?: boolean;
  crawl_depth?: number | null;
  viewports: string[];
  started_at: string | null;
  pages: FtPage[];
  steps: FtStepResult[];
  artifacts: FtArtifact[];
  artifacts_expired: boolean;
  error: RunError | null;
  forms: FtForm[];
  suggested_steps: ScenarioStep[];
  ai_values: AiValuesInfo | null;
}

export interface ProjectGroup {
  project_id: string;
  project_name: string;
  run_count: number;
  latest_status: RunStatus | string;
  last_target_url: string;
  last_run_at: string | null;
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface UpmProject {
  id: string;
  title: string;
}

// ── requests ────────────────────────────────────────────────────────────────
/** project_name is never part of this body (it only goes to UPM when a project is created). */
export interface CreateRunBody {
  target_url: string;
  mode: RunMode;
  viewports: Viewport[];
  ownership_confirmed: boolean;
  /** smoke only */
  crawl_depth?: 0 | 1;
  /** scenario only */
  allow_submit?: boolean;
  secrets?: SecretInput[];
  steps?: ScenarioStep[];
  /** observe only */
  ai_values?: boolean;
}

/** Answer of POST .../ai-scenario-suggestions/ (advisory: nothing is executed). */
export interface AiSuggestion {
  suggested_steps: ScenarioStep[];
  warnings: string[];
}

export interface AiSuggestBody {
  target_url: string;
  goal: string;
  secret_names?: string[];
  context?: 'none' | 'page';
}

export interface CreateRunResult {
  run_id: string;
  status: string;
  /** observe may answer with the finished report (200) instead of 202 */
  report: RunDetail | null;
}

// ── errors ──────────────────────────────────────────────────────────────────
/** Every API method throws this, never a raw axios error. */
export class FtProblem extends Error {
  status: number;
  code: string;
  details: Record<string, unknown>;
  /** seconds, from the Retry-After header / details.retry_after_seconds (429) */
  retryAfter: number | null;

  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}, retryAfter: number | null = null) {
    super(message);
    this.name = 'FtProblem';
    this.status = status;
    this.code = code;
    this.details = details;
    this.retryAfter = retryAfter;
  }
}

export interface FrontendTestsApi {
  listProjects(opts?: { cursor?: string | null }): Promise<Page<ProjectGroup>>;
  listRuns(projectId: string, opts?: { status?: string; cursor?: string | null }): Promise<Page<RunListItem>>;
  createRun(projectId: string, body: CreateRunBody): Promise<CreateRunResult>;
  getRun(projectId: string, runId: string): Promise<RunDetail>;
  getArtifact(projectId: string, runId: string, artifactId: string): Promise<Blob>;
  /** AI scenario suggestions (backend spec 08); the steps are only a draft for the user to review */
  suggestSteps(projectId: string, body: AiSuggestBody): Promise<AiSuggestion>;
  /** UPM side: project picker and "create project" (the run itself never carries a name) */
  listUpmProjects(): Promise<UpmProject[]>;
  createUpmProject(name: string): Promise<UpmProject>;
  getProjectName(projectId: string): Promise<string | null>;
}
