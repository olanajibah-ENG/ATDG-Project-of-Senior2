/**
 * services/frontendTestsApi.service.ts
 * ---------------------------------------------------------------------------
 * HTTP client for Feature 6 (frontend testing of a live website), following the
 * "F6 Frontend Developer Handoff".
 *
 * Mock or real back end, ONE env variable:
 *     VITE_FRONTEND_TESTS_MOCK=true    -> simulated data
 *     VITE_FRONTEND_TESTS_MOCK=false   -> real back end (default: the F6 back end exists now)
 *
 * The real back end (Analysis service, specs 01-08) differs from the first hand-off, so this file adapts:
 *   - routes end with "/" and there is no projects-list endpoint: the list is built from the UPM projects
 *     plus GET .../frontend-runs/ of each one;
 *   - the list answers {runs, total} (no cursor, no status filter): paging/filtering is done here;
 *   - POST bodies use the back-end step format (see toBackendStep), secrets as {NAME: value},
 *     and smoke needs max_pages (otherwise only the home page is tested);
 *   - AI scenario suggestions: POST .../ai-scenario-suggestions/.
 *
 * Every method throws `FtProblem` (status + code + message + details + retryAfter), never a raw axios error.
 * Read calls (GET) retry a 503 up to 3 times with 1 s / 2 s / 4 s back-off; POST is never retried here
 * (and a 429 is never retried: the user presses Start run again).
 */
import axios from 'axios';
import apiClient from './apiClient';
import apiService from './api.service';
import { mockFrontendTestsApi } from './frontendTestsMock.service';
import { normalizeCreate, normalizePageOf, normalizeRunDetail, normalizeRunListItem } from './frontendTestsNormalize';
import { fromBackendStep, toBackendStep } from './frontendTestsUtils';
import { FtProblem, type CreateRunBody, type FrontendTestsApi, type ProjectGroup, type RunListItem, type UpmProject } from '../types/frontendTests';

export const USE_FRONTEND_TESTS_MOCK: boolean = String(import.meta.env.VITE_FRONTEND_TESTS_MOCK ?? 'false') === 'true';

const BASE = '/api/analysis/tests/projects';
const runsUrl = (projectId: string) => `${BASE}/${encodeURIComponent(projectId)}/frontend-runs/`;
const runUrl = (projectId: string, runId: string) => `${runsUrl(projectId)}${encodeURIComponent(runId)}/`;
const suggestUrl = (projectId: string) => `${BASE}/${encodeURIComponent(projectId)}/ai-scenario-suggestions/`;

// ── errors ──────────────────────────────────────────────────────────────────
const codeFromStatus = (status: number): string => {
  switch (status) {
    case 400: return 'validation_error';
    case 401: return 'unauthorized';
    case 403: return 'forbidden';
    case 404: return 'not_found';
    case 410: return 'artifacts_expired';
    case 502: return 'assist_invalid';
    case 429: return 'rate_limited';
    case 503: return 'service_unavailable';
    default: return 'unknown';
  }
};

/** An error body can arrive as a Blob when the request asked for responseType "blob" (artifacts). */
const readBody = async (data: unknown): Promise<unknown> => {
  if (typeof Blob !== 'undefined' && data instanceof Blob) {
    try {
      return JSON.parse(await data.text());
    } catch {
      return null;
    }
  }
  return data;
};

export const toProblem = async (err: unknown): Promise<FtProblem> => {
  if (err instanceof FtProblem) return err;
  if (axios.isAxiosError(err)) {
    if (!err.response) return new FtProblem(0, 'network', err.message || 'Network error');
    const { status, headers } = err.response;
    const data = (await readBody(err.response.data)) as Record<string, unknown> | null;
    const e = data && typeof data.error === 'object' && data.error ? (data.error as Record<string, unknown>) : null;
    const code = typeof e?.code === 'string' ? e.code : typeof data?.code === 'string' ? (data.code as string) : codeFromStatus(status);
    const message = typeof e?.message === 'string' ? e.message : typeof data?.detail === 'string' ? (data.detail as string) : err.message;
    const details = e && typeof e.details === 'object' && e.details ? (e.details as Record<string, unknown>) : {};
    const header = Number(headers?.['retry-after']);
    const fromBody = Number(details.retry_after_seconds);
    const retryAfter = Number.isFinite(header) && header > 0 ? header : Number.isFinite(fromBody) && fromBody > 0 ? fromBody : null;
    return new FtProblem(status, code, message, details, retryAfter);
  }
  return new FtProblem(0, 'unknown', err instanceof Error ? err.message : 'Unknown error');
};

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/** GET helper: converts errors and retries 503 (max 3 times, 1 s / 2 s / 4 s). */
async function get<T>(fn: () => Promise<{ data: T }>): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try {
      return (await fn()).data;
    } catch (e) {
      const p = await toProblem(e);
      if (p.status === 503 && attempt < 3) {
        await sleep(1000 * 2 ** attempt);
        continue;
      }
      throw p;
    }
  }
}

// ── helpers of the real implementation ──────────────────────────────────────
const MAX_PAGES_DEEP_CRAWL = 10;

/** Every UPM project of the user (the server returns at most 100 per page). */
async function fetchAllUpmProjects(): Promise<UpmProject[]> {
  const all: UpmProject[] = [];
  for (let page = 1; page <= 50; page++) {
    const res: unknown = await apiService.projects.list(page, 100);
    const list = Array.isArray(res) ? res : (res as { results?: unknown[] } | null)?.results;
    if (!Array.isArray(list)) throw new Error('unexpected project list');
    for (const p of list) {
      if (p && typeof (p as { id?: unknown }).id === 'string') all.push({ id: String((p as { id: string }).id), title: String((p as { title?: unknown }).title ?? '') });
    }
    if (Array.isArray(res) || !(res as { next?: unknown } | null)?.next) break;
  }
  return all;
}

const byNewest = (a: RunListItem, b: RunListItem) => (Date.parse(b.created_at ?? '') || 0) - (Date.parse(a.created_at ?? '') || 0);

async function fetchRuns(projectId: string): Promise<RunListItem[]> {
  const data = await get(() => apiClient.get(runsUrl(projectId)));
  return normalizePageOf(data, normalizeRunListItem).items.sort(byNewest);
}

/** The editor format -> the JSON of POST .../frontend-runs/ (spec 07). */
const toBackendBody = (body: CreateRunBody): Record<string, unknown> => {
  if (body.mode === 'smoke') {
    return {
      target_url: body.target_url,
      mode: 'smoke',
      ownership_confirmed: true,
      crawl_depth: body.crawl_depth ?? 1,
      // without max_pages the back end tests the home page only, even with crawl_depth 1
      max_pages: (body.crawl_depth ?? 1) === 0 ? 1 : MAX_PAGES_DEEP_CRAWL,
    };
  }
  const secrets: Record<string, string> = {};
  for (const s of body.secrets ?? []) secrets[s.name] = s.value;
  return {
    target_url: body.target_url,
    mode: 'scenario',
    ownership_confirmed: true,
    viewports: body.viewports,
    allow_submit: body.allow_submit === true,
    steps: (body.steps ?? []).map(toBackendStep),
    ...(Object.keys(secrets).length > 0 ? { secrets } : {}),
  };
};

// ── real implementation ─────────────────────────────────────────────────────
const realApi: FrontendTestsApi = {
  /** No endpoint exists for "all my runs grouped by project", so it is built from UPM projects + their runs. */
  async listProjects() {
    let projects: UpmProject[];
    try {
      projects = await fetchAllUpmProjects();
    } catch (e) {
      throw await toProblem(e);
    }
    const groups: ProjectGroup[] = [];
    const queue = [...projects];
    const worker = async () => {
      for (let p = queue.shift(); p; p = queue.shift()) {
        try {
          const runs = await fetchRuns(p.id);
          if (runs.length === 0) continue;
          groups.push({
            project_id: p.id,
            project_name: p.title,
            run_count: runs.length,
            latest_status: String(runs[0].status),
            last_target_url: runs[0].target_url,
            last_run_at: runs[0].created_at,
          });
        } catch {
          /* a project the user cannot read (404/403) or a transient error: skip it */
        }
      }
    };
    await Promise.all(Array.from({ length: Math.min(5, queue.length) }, worker));
    groups.sort((a, b) => (Date.parse(b.last_run_at ?? '') || 0) - (Date.parse(a.last_run_at ?? '') || 0));
    return { items: groups, next_cursor: null };
  },

  /** The back end has no cursor and no status filter: the filter is applied here. */
  async listRuns(projectId, opts = {}) {
    const runs = await fetchRuns(projectId);
    return { items: opts.status ? runs.filter((r) => r.status === opts.status) : runs, next_cursor: null };
  },

  async createRun(projectId, body) {
    try {
      const res = await apiClient.post(runsUrl(projectId), toBackendBody(body));
      return normalizeCreate(res.data, projectId);
    } catch (e) {
      throw await toProblem(e);
    }
  },

  async suggestSteps(projectId, body) {
    try {
      const res = await apiClient.post(suggestUrl(projectId), {
        target_url: body.target_url,
        goal: body.goal,
        ownership_confirmed: true,
        context: body.context ?? 'none',
        ...(body.secret_names && body.secret_names.length > 0 ? { secret_names: body.secret_names } : {}),
      });
      const data = (res.data ?? {}) as { suggested_steps?: unknown; warnings?: unknown };
      return {
        suggested_steps: Array.isArray(data.suggested_steps) ? data.suggested_steps.map(fromBackendStep) : [],
        warnings: Array.isArray(data.warnings) ? data.warnings.map(String) : [],
      };
    } catch (e) {
      throw await toProblem(e);
    }
  },

  async getRun(projectId, runId) {
    const data = await get(() => apiClient.get(runUrl(projectId, runId)));
    return normalizeRunDetail(data, projectId);
  },

  /** An <img src> cannot send the JWT, so artifacts are fetched as authenticated blobs. */
  async getArtifact(projectId, runId, artifactId) {
    try {
      const res = await apiClient.get(`${runUrl(projectId, runId)}artifacts/${encodeURIComponent(artifactId)}/`, { responseType: 'blob' });
      return res.data as Blob;
    } catch (e) {
      throw await toProblem(e);
    }
  },

  // UPM side. The hand-off marks these routes (A): the project routes already used by the dashboard are reused.
  async listUpmProjects(): Promise<UpmProject[]> {
    try {
      return await fetchAllUpmProjects();
    } catch (e) {
      throw await toProblem(e);
    }
  },

  async createUpmProject(name) {
    try {
      const p = await apiService.projects.create({ title: name, description: '' });
      return { id: String(p.id), title: p.title };
    } catch (e) {
      throw await toProblem(e);
    }
  },

  async getProjectName(projectId) {
    try {
      const p = await apiService.projects.get(projectId);
      return p.title ?? null;
    } catch {
      return null;
    }
  },
};

export const frontendTestsApi: FrontendTestsApi = USE_FRONTEND_TESTS_MOCK ? mockFrontendTestsApi : realApi;
export default frontendTestsApi;