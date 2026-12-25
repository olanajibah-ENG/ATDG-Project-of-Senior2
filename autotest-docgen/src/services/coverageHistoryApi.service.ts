/**
 * services/coverageHistoryApi.service.ts
 * Read-only client of the coverage history endpoints (Analysis service, F3):
 *   GET  history/?from=&to=&source=      -> CoveragePoint[]
 *   GET  {snapshot_id}/                  -> CoverageSnapshot
 *   GET  compare/?a=&b=                  -> CoverageCompare
 * apiClient adds the Bearer token for /api/analysis/tests/ . Trailing slashes are required.
 * Every method throws ApiProblem (400 / 401 / 403 / 404 / 503 ...): the UI branches on `status`.
 */
import apiClient from './apiClient';
import { toProblem } from './testsApi.service';
import type { CoverageCompare, CoverageFileEntry, CoverageHistoryResult, CoveragePoint, CoverageSnapshot, HistoryFilters } from '../types/coverageHistory';

const base = (projectId: string) => `/api/analysis/tests/projects/${encodeURIComponent(projectId)}/coverage/`;

const numOrNull = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

const toPoint = (raw: unknown): CoveragePoint | null => {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  if (typeof r.snapshot_id !== 'string') return null;
  const point: CoveragePoint = {
    snapshot_id: r.snapshot_id,
    project_id: String(r.project_id ?? ''),
    version: typeof r.version === 'number' ? r.version : Number(r.version) || 0,
    timestamp: String(r.timestamp ?? ''),
    line_pct: numOrNull(r.line_pct),
    branch_pct: numOrNull(r.branch_pct),
    source: String(r.source ?? ''),
    partial: r.partial === true,
  };
  if (typeof r.commit === 'string' && r.commit) point.commit = r.commit;
  if (typeof r.affected_run_id === 'string') point.affected_run_id = r.affected_run_id;
  if (typeof r.publishing_attempt === 'number') point.publishing_attempt = r.publishing_attempt;
  if (typeof r.provenance === 'string') point.provenance = r.provenance;
  return point;
};

const toFiles = (raw: unknown): CoverageFileEntry[] =>
  (Array.isArray(raw) ? raw : []).flatMap((f) => {
    if (!f || typeof f !== 'object') return [];
    const o = f as Record<string, unknown>;
    return typeof o.path === 'string' ? [{ path: o.path, line_pct: numOrNull(o.line_pct), branch_pct: numOrNull(o.branch_pct),
      ...(typeof o.provenance === 'string' ? { provenance: o.provenance } : {}) }] : [];
  });

async function getHistoryWithAvailability(projectId: string, filters: HistoryFilters = {}): Promise<CoverageHistoryResult> {
    const params = new URLSearchParams();
    params.set('include_availability', 'true');
    if (filters.from) params.set('from', filters.from);
    if (filters.to) params.set('to', filters.to);
    if (filters.source?.trim()) params.set('source', filters.source.trim());
    const query = params.toString();
    try {
      const res = await apiClient.get(`${base(projectId)}history/${query ? `?${query}` : ''}`);
      const raw: unknown[] = Array.isArray(res.data) ? res.data : (Array.isArray(res.data?.points) ? res.data.points : []);
      return { points: raw.map(toPoint).filter((p): p is CoveragePoint => p !== null),
        affected_unavailable: res.data?.affected_unavailable === true || res.headers['x-affected-unavailable'] === 'true' };
    } catch (e) {
      throw toProblem(e);
    }
}

export const coverageHistoryApi = {
  getHistoryWithAvailability,
  async getHistory(projectId: string, filters: HistoryFilters = {}): Promise<CoveragePoint[]> {
    return (await getHistoryWithAvailability(projectId, filters)).points;
  },

  async getSnapshot(projectId: string, snapshotId: string): Promise<CoverageSnapshot> {
    try {
      const res = await apiClient.get(`${base(projectId)}${encodeURIComponent(snapshotId)}/`);
      const point = toPoint(res.data);
      if (!point) throw toProblem(new Error('Unexpected snapshot response'));
      return { ...point, files: toFiles((res.data as Record<string, unknown>).files) };
    } catch (e) {
      throw toProblem(e);
    }
  },

  async compare(projectId: string, a: string, b: string): Promise<CoverageCompare> {
    const params = new URLSearchParams({ a, b });
    try {
      const res = await apiClient.get(`${base(projectId)}compare/?${params.toString()}`);
      const d = (res.data ?? {}) as Record<string, unknown>;
      const s = (d.summary ?? {}) as Record<string, unknown>;
      const count = (k: string) => (typeof s[k] === 'number' ? (s[k] as number) : 0);
      return {
        a: String(d.a ?? a),
        b: String(d.b ?? b),
        summary: { improved: count('improved'), regressed: count('regressed'), unchanged: count('unchanged'), added: count('added'), removed: count('removed') },
        files: (Array.isArray(d.files) ? d.files : []).flatMap((f) => {
          if (!f || typeof f !== 'object') return [];
          const o = f as Record<string, unknown>;
          return typeof o.path === 'string'
            ? [{ path: o.path, line_delta: numOrNull(o.line_delta), branch_delta: numOrNull(o.branch_delta), status: String(o.status ?? ''),
              ...(typeof o.before_provenance === 'string' ? { before_provenance: o.before_provenance } : {}),
              ...(typeof o.after_provenance === 'string' ? { after_provenance: o.after_provenance } : {}) }]
            : [];
        }),
      };
    } catch (e) {
      throw toProblem(e);
    }
  },
};
