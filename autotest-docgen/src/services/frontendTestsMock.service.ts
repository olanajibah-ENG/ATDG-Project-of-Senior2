/**
 * services/frontendTestsMock.service.ts
 * ---------------------------------------------------------------------------
 * In-memory stand-in for the F6 back end (used while VITE_FRONTEND_TESTS_MOCK is not "false").
 * Data lives in the page only and resets on reload. Nothing here touches the network.
 *
 * Handy URLs to see every UI state:
 *   ...rate-limit...   -> 429 with a countdown            ...unavailable... -> 503 banner
 *   ...clean...        -> smoke without failures           ...fail...        -> scenario fails at the first expect_*
 *   ...envfail...      -> run ends in environment_error    localhost / 10.x  -> target_not_allowed
 * A new smoke / scenario run goes queued (2 s) -> running (4 s) -> finished, so polling can be watched.
 * observe answers at once with the finished report (the hand-off is unclear about this, so the UI handles both).
 */
import {
  FtProblem,
  type CreateRunBody, type CreateRunResult, type FrontendTestsApi, type FtArtifact, type FtCheck, type FtForm,
  type FtPage, type FtStepResult, type Page, type ProjectGroup, type RunDetail, type RunListItem, type ScenarioStep, type UpmProject,
} from '../types/frontendTests';
import { validateTargetUrl } from './frontendTestsUtils';

const delay = (ms = 250) => new Promise<void>((r) => setTimeout(r, ms));
const hex = (n: number) => Array.from({ length: n }, () => Math.floor(Math.random() * 16).toString(16)).join('');
const iso = (ms: number) => new Date(ms).toISOString();

interface MockRun {
  detail: RunDetail;
  body: CreateRunBody | null;
  createdMs: number;
  /** false = status follows the clock until it is finalized */
  fixed: boolean;
}

const CHECKS = ['page_loads', 'not_blank', 'title_present', 'no_js_errors', 'no_failed_requests', 'no_broken_images', 'no_horizontal_overflow', 'broken_links'];

const buildChecks = (pageIdx: number, viewport: string, clean: boolean): FtCheck[] =>
  CHECKS.map((name): FtCheck => {
    if (!clean && name === 'no_js_errors' && pageIdx === 0 && viewport === 'mobile') return { name, status: 'failed', message: 'TypeError: x is undefined' };
    if (!clean && name === 'no_horizontal_overflow' && viewport === 'mobile') return { name, status: 'failed', message: 'scrollWidth 512 > clientWidth 375' };
    if (name === 'broken_links' && pageIdx > 0) return { name, status: 'skipped', message: null };
    return { name, status: 'passed', message: null };
  });

const smokeResult = (runId: string, url: string, body: CreateRunBody): Pick<RunDetail, 'pages' | 'artifacts' | 'summary'> => {
  const clean = url.includes('clean');
  const paths = body.crawl_depth === 0 ? ['/'] : ['/', '/about'];
  const pages: FtPage[] = [];
  const artifacts: FtArtifact[] = [];
  const origin = new URL(url).origin;
  let n = 0;
  for (const vp of body.viewports) {
    paths.forEach((p, i) => {
      const id = `fa_${runId.slice(3, 9)}${n++}`;
      pages.push({ url: origin + p, viewport: vp, http_status: 200, load_ms: 600 + i * 240, screenshot_artifact_id: id, checks: buildChecks(i, vp, clean) });
      artifacts.push({ id, type: 'screenshot', viewport: vp, page_url: origin + p, content_type: 'image/svg+xml', size_bytes: 18342 });
    });
    artifacts.push({ id: `fa_${runId.slice(3, 9)}t${vp[0]}`, type: 'trace', viewport: vp, content_type: 'application/zip', size_bytes: 4821001 });
  }
  const all = pages.flatMap((p) => p.checks);
  return {
    pages, artifacts,
    summary: {
      pages: new Set(pages.map((p) => p.url)).size,
      checks_total: all.length,
      passed: all.filter((c) => c.status === 'passed').length,
      failed: all.filter((c) => c.status === 'failed').length,
    },
  };
};

const scenarioResult = (runId: string, url: string, steps: ScenarioStep[]): Pick<RunDetail, 'steps' | 'artifacts' | 'summary'> => {
  const failAt = url.includes('fail') ? steps.findIndex((s) => String(s.action).startsWith('expect_')) : -1;
  const results: FtStepResult[] = steps.map((s, index) => {
    if (failAt >= 0 && index > failAt) return { index, action: String(s.action), status: 'skipped', duration_ms: 0, message: `skipped after failed step ${failAt}`, screenshot_artifact_id: null };
    if (index === failAt) return { index, action: String(s.action), status: 'failed', duration_ms: 5003, message: 'URL does not contain /dashboard (got /login?error=1)', screenshot_artifact_id: `fa_${runId.slice(3, 9)}x` };
    return { index, action: String(s.action), status: 'passed', duration_ms: 120 + index * 45, message: null, screenshot_artifact_id: null };
  });
  const artifacts: FtArtifact[] = [{ id: `fa_${runId.slice(3, 9)}tr`, type: 'trace', viewport: 'desktop', content_type: 'application/zip', size_bytes: 3100022 }];
  if (failAt >= 0) artifacts.unshift({ id: `fa_${runId.slice(3, 9)}x`, type: 'screenshot', viewport: 'desktop', page_url: url, content_type: 'image/svg+xml', size_bytes: 91220 });
  return {
    steps: results, artifacts,
    summary: {
      steps_total: results.length,
      passed: results.filter((r) => r.status === 'passed').length,
      failed: results.filter((r) => r.status === 'failed').length,
      skipped: results.filter((r) => r.status === 'skipped').length,
    },
  };
};

const observeResult = (aiValues: boolean): Pick<RunDetail, 'forms' | 'suggested_steps' | 'ai_values' | 'summary'> => {
  const forms: FtForm[] = [{
    form_id: 'f1', action: '/contact', same_origin: true,
    fields: [
      { field_id: 'f1_1', label: 'Email', type: 'email', required: true },
      { field_id: 'f1_2', label: 'Message', type: 'textarea', required: true },
      { field_id: 'f1_3', label: 'Password', type: 'password', skipped: true, skip_reason: 'password' },
    ],
  }];
  return {
    forms,
    suggested_steps: [
      { action: 'goto', url: '/contact' },
      { action: 'fill', target: { type: 'label', value: 'Email' }, value: 'test@example.test' },
      { action: 'fill', target: { type: 'label', value: 'Message' }, value: aiValues ? 'Hello, I would like some information.' : 'Hello world' },
      { action: 'screenshot', name: 'contact_filled' },
    ],
    ai_values: { status: aiValues ? 'done' : 'not_requested', calls: aiValues ? 1 : 0 },
    summary: { forms: forms.length },
  };
};

const blank = (over: Partial<RunDetail>): RunDetail => ({
  run_id: '', project_id: '', status: 'queued', mode: 'smoke', target_url: '', created_at: null, finished_at: null, summary: null,
  crawl_depth: null, viewports: ['desktop'], started_at: null, pages: [], steps: [], artifacts: [], artifacts_expired: false, error: null,
  forms: [], suggested_steps: [], ai_values: null, ...over,
});

// ── seed data (the examples of the hand-off) ────────────────────────────────
const projects: UpmProject[] = [
  { id: '42', title: 'example.com' },
  { id: '57', title: 'staging.shop.io' },
  { id: '63', title: 'my-app.vercel.app' },
  { id: '70', title: 'empty-demo.com' },
];

const T0 = Date.now() - 3600_000;
const seedSmoke = (runId: string, projectId: string, url: string, at: number, status: string, expired = false): MockRun => {
  const body: CreateRunBody = { target_url: url, mode: 'smoke', crawl_depth: 1, viewports: ['desktop', 'mobile'], ownership_confirmed: true };
  const res = smokeResult(runId, url, body);
  const detail = blank({
    run_id: runId, project_id: projectId, status, mode: 'smoke', target_url: url, crawl_depth: 1, viewports: ['desktop', 'mobile'],
    created_at: iso(at), started_at: iso(at + 3000), finished_at: iso(at + 41000), ...res,
    artifacts: expired ? [] : res.artifacts, artifacts_expired: expired,
  });
  return { detail, body, createdMs: at, fixed: true };
};

const runs: MockRun[] = [
  seedSmoke('fr_3f9a1c2b7d4e', '42', 'https://example.com', T0 + 1000, 'completed_with_issues'),
  {
    createdMs: T0 - 3000_000, fixed: true, body: null,
    detail: blank({
      run_id: 'fr_8b21c4d0e9aa', project_id: '42', status: 'completed_with_issues', mode: 'scenario', target_url: 'https://example.com/login',
      created_at: iso(T0 - 3000_000), started_at: iso(T0 - 2999_000), finished_at: iso(T0 - 2978_000),
      ...scenarioResult('fr_8b21c4d0e9aa', 'https://example.com/login fail', [
        { action: 'goto', url: '/login' }, { action: 'fill' }, { action: 'fill' }, { action: 'click' }, { action: 'expect_url', contains: '/dashboard' }, { action: 'screenshot', name: 'dashboard' },
      ]),
    }),
  },
  {
    createdMs: T0 - 600_000, fixed: true, body: null,
    detail: blank({
      run_id: 'fr_5d02aa17c3be', project_id: '42', status: 'completed', mode: 'observe', target_url: 'https://example.com/contact',
      created_at: iso(T0 - 600_000), started_at: iso(T0 - 599_000), finished_at: iso(T0 - 590_000), ...observeResult(true),
    }),
  },
  seedSmoke('fr_a0c1d2e3f4b5', '57', 'https://staging.shop.io', T0 - 90_000_000, 'completed'),
  seedSmoke('fr_c9d8e7f6a5b4', '57', 'https://staging.shop.io', T0 - 2_700_000_000, 'completed', true),
  {
    createdMs: T0 - 7200_000, fixed: true, body: null,
    detail: blank({
      run_id: 'fr_0f1e2d3c4b5a', project_id: '63', status: 'failed', mode: 'smoke', target_url: 'http://my-app.vercel.app', crawl_depth: 1,
      created_at: iso(T0 - 7200_000), started_at: iso(T0 - 7199_000), finished_at: iso(T0 - 7190_000),
      error: { code: 'navigation_failed', message: 'The page did not load: net::ERR_CONNECTION_TIMED_OUT' },
    }),
  },
];

/** The run as the API would show it right now (status follows the clock for new runs). */
const current = (r: MockRun): RunDetail => {
  if (r.fixed) return r.detail;
  const age = Date.now() - r.createdMs;
  if (age < 2000) return { ...r.detail, status: 'queued', summary: null, pages: [], steps: [], artifacts: [] };
  if (age < 6000) return { ...r.detail, status: 'running', started_at: iso(r.createdMs + 2000), summary: null, pages: [], steps: [], artifacts: [] };

  const b = r.body as CreateRunBody;
  const url = r.detail.target_url;
  let done: RunDetail;
  if (url.includes('envfail')) {
    done = { ...r.detail, status: 'environment_error', error: { code: 'environment_error', message: 'The browser container could not start.' } };
  } else if (b.mode === 'scenario') {
    const res = scenarioResult(r.detail.run_id, url, b.steps ?? []);
    done = { ...r.detail, ...res, status: (res.summary?.failed ?? 0) > 0 ? 'completed_with_issues' : 'completed' };
  } else {
    const res = smokeResult(r.detail.run_id, url, b);
    done = { ...r.detail, ...res, status: (res.summary?.failed ?? 0) > 0 ? 'completed_with_issues' : 'completed' };
  }
  done = { ...done, started_at: iso(r.createdMs + 2000), finished_at: iso(r.createdMs + 6000) };
  r.detail = done;
  r.fixed = true;
  return done;
};

const toListItem = (d: RunDetail): RunListItem => ({
  run_id: d.run_id, status: d.status, mode: d.mode, target_url: d.target_url, created_at: d.created_at, finished_at: d.finished_at, summary: d.summary,
});

const findRun = (projectId: string, runId: string): MockRun => {
  const r = runs.find((x) => x.detail.run_id === runId && x.detail.project_id === projectId);
  if (!r) throw new FtProblem(404, 'not_found', 'Run not found', { resource: 'run' });
  return r;
};

const requireProject = (projectId: string) => {
  if (!projects.some((p) => p.id === projectId)) throw new FtProblem(404, 'not_found', 'Project not found', { resource: 'project' });
};

export const mockFrontendTestsApi: FrontendTestsApi = {
  async suggestSteps(projectId, body) {
    await delay(600);
    requireProject(projectId);
    return {
      suggested_steps: [
        { action: 'goto', url: '/' },
        { action: 'click', target: { type: 'role', value: 'link', name: body.goal.slice(0, 40) || 'Login' } },
        { action: 'expect_url', contains: '/' },
      ],
      warnings: ['Mock suggestion: review every step before running.'],
    };
  },

  async listProjects(): Promise<Page<ProjectGroup>> {
    await delay();
    const groups = new Map<string, MockRun[]>();
    for (const r of runs) groups.set(r.detail.project_id, [...(groups.get(r.detail.project_id) ?? []), r]);
    const items: ProjectGroup[] = [];
    groups.forEach((list, projectId) => {
      const project = projects.find((p) => p.id === projectId);
      if (!project) return;
      const latest = [...list].sort((a, b) => b.createdMs - a.createdMs)[0];
      const d = current(latest);
      items.push({ project_id: projectId, project_name: project.title, run_count: list.length, latest_status: d.status, last_target_url: d.target_url, last_run_at: d.finished_at ?? d.created_at });
    });
    items.sort((a, b) => (b.last_run_at ?? '').localeCompare(a.last_run_at ?? ''));
    return { items, next_cursor: null };
  },

  async listRuns(projectId, opts = {}): Promise<Page<RunListItem>> {
    await delay();
    requireProject(projectId);
    const items = runs
      .filter((r) => r.detail.project_id === projectId)
      .sort((a, b) => b.createdMs - a.createdMs)
      .map((r) => toListItem(current(r)))
      .filter((r) => !opts.status || r.status === opts.status);
    return { items, next_cursor: null };
  },

  async createRun(projectId, body): Promise<CreateRunResult> {
    await delay(400);
    requireProject(projectId);
    if (!body.ownership_confirmed) throw new FtProblem(400, 'validation_error', 'Invalid request', { ownership_confirmed: ['You must confirm that you own or may test this site'] });
    if (validateTargetUrl(body.target_url)) throw new FtProblem(400, 'target_not_allowed', 'Target is not a public http(s) address on port 80 or 443');
    if (body.mode === 'smoke' && body.crawl_depth !== 0 && body.crawl_depth !== 1) throw new FtProblem(400, 'validation_error', 'Invalid request', { crawl_depth: ['Must be 0 or 1'] });
    if (body.mode === 'scenario' && (!body.steps || body.steps.length < 1 || body.steps.length > 30)) throw new FtProblem(400, 'validation_error', 'Invalid request', { steps: ['Between 1 and 30 steps'] });
    if (body.target_url.includes('rate-limit')) throw new FtProblem(429, 'rate_limited', 'Too many runs', { limit: '1 active, 20 per day', retry_after_seconds: 10 }, 10);
    if (body.target_url.includes('unavailable')) throw new FtProblem(503, 'service_unavailable', 'Rate-limit store unavailable');

    const runId = `fr_${hex(12)}`;
    const now = Date.now();
    const detail = blank({
      run_id: runId, project_id: projectId, status: 'queued', mode: body.mode, target_url: body.target_url,
      crawl_depth: body.mode === 'smoke' ? body.crawl_depth ?? 1 : null, viewports: body.viewports, created_at: iso(now),
    });
    if (body.mode === 'observe') {
      const done = { ...detail, status: 'completed', started_at: iso(now), finished_at: iso(now + 900), ...observeResult(body.ai_values === true) };
      runs.push({ detail: done, body, createdMs: now, fixed: true });
      return { run_id: runId, status: 'completed', report: done };
    }
    runs.push({ detail, body, createdMs: now, fixed: false });
    return { run_id: runId, status: 'queued', report: null };
  },

  async getRun(projectId, runId): Promise<RunDetail> {
    await delay(150);
    requireProject(projectId);
    return current(findRun(projectId, runId));
  },

  async getArtifact(projectId, runId, artifactId): Promise<Blob> {
    await delay(200);
    const r = findRun(projectId, runId);
    if (r.detail.artifacts_expired) throw new FtProblem(410, 'artifacts_expired', 'Artifacts were purged after retention');
    const a = current(r).artifacts.find((x) => x.id === artifactId);
    if (!a) throw new FtProblem(404, 'not_found', 'Artifact not found', { resource: 'artifact' });
    if (a.type === 'trace') return new Blob(['mock trace'], { type: 'application/zip' });
    const label = `${a.viewport ?? ''} ${a.page_url ?? ''}`.trim();
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${a.viewport === 'mobile' ? 375 : 960}" height="${a.viewport === 'mobile' ? 640 : 540}"><rect width="100%" height="100%" fill="#eef2ff"/><rect width="100%" height="44" fill="#4f46e5"/><text x="16" y="28" fill="#fff" font-family="sans-serif" font-size="14">MOCK SCREENSHOT</text><text x="16" y="90" fill="#1e293b" font-family="sans-serif" font-size="13">${label.replace(/[<&]/g, '')}</text></svg>`;
    return new Blob([svg], { type: 'image/svg+xml' });
  },

  async listUpmProjects(): Promise<UpmProject[]> {
    await delay(120);
    return projects.map((p) => ({ ...p }));
  },

  async createUpmProject(name): Promise<UpmProject> {
    await delay(200);
    const p = { id: String(100 + projects.length), title: name };
    projects.push(p);
    return { ...p };
  },

  async getProjectName(projectId): Promise<string | null> {
    return projects.find((p) => p.id === projectId)?.title ?? null;
  },
};