/**
 * components/Tests/CoverageHistoryView.tsx
 * Coverage history of ONE project (spec 011), read-only for the owner and for reviewers:
 *   US1  chart of line / branch coverage + the list of points (version, local time, source, partial, commit)
 *   US2  click a point -> totals + per-file table
 *   US3  pick baseline (a) and target (b) -> summary counts + per-file deltas with the status from the API
 * Dashboard on top: KPI cards, trend chart (area + lines), per-file bars of the latest snapshot, and a diverging
 * bar chart for comparisons (pieces live in CoverageCharts.tsx so the reviewer tab can reuse them).
 * Null values are "—" (never 0) and leave a gap in the chart. Status is text, not only colour.
 * Loading / empty / error states are separate. Late answers of an older project / snapshot / comparison are ignored.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { GitBranch, GitCompare, Loader2, LineChart } from 'lucide-react';
import { coverageHistoryApi } from '../../services/coverageHistoryApi.service';
import { toProblem } from '../../services/testsApi.service';
import { useTestsT } from '../../locales/testsTranslations';
import { ApiProblem } from '../../types/tests';
import type { CoverageCompare, CoveragePoint, CoverageSnapshot } from '../../types/coverageHistory';
import ErrorBanner from './ErrorBanner';
import AffectedRunsPanel from './AffectedRunsPanel';
import { formatWhen } from './format';
import type { TestsProject } from './TestsModalHost';
import {
  COVERAGE_TARGET, DASH, DeltaBadge, DeltaBars, FileBars, KpiCard, TrendChart,
  coverageTone, pct, signed, sortByTime,
} from './CoverageCharts';
import type { CoverageMetric } from './CoverageCharts';

// ── main view ──────────────────────────────────────────────────────────────
interface Props {
  project: TestsProject;
}

const CoverageHistoryView: React.FC<Props> = ({ project }) => {
  const { t, label, language } = useTestsT();
  const projectId = project.id;

  const [reload, setReload] = useState(0);
  const [points, setPoints] = useState<CoveragePoint[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiProblem | null>(null);
  const [source, setSource] = useState('');
  const [appliedSource, setAppliedSource] = useState('');
  const [affectedUnavailable, setAffectedUnavailable] = useState(false);
  const [showAffected, setShowAffected] = useState(false);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<CoverageSnapshot | null>(null);
  const [snapLoading, setSnapLoading] = useState(false);
  const [snapError, setSnapError] = useState<ApiProblem | null>(null);

  // dashboard: the newest snapshot feeds the KPI "files below target" and the per-file bars
  const [latestSnap, setLatestSnap] = useState<CoverageSnapshot | null>(null);
  const [latestLoading, setLatestLoading] = useState(false);
  const [latestError, setLatestError] = useState<ApiProblem | null>(null);
  const [metric, setMetric] = useState<CoverageMetric>('line');

  const [aId, setAId] = useState('');
  const [bId, setBId] = useState('');
  const [compare, setCompare] = useState<CoverageCompare | null>(null);
  const [cmpLoading, setCmpLoading] = useState(false);
  const [cmpError, setCmpError] = useState<ApiProblem | null>(null);

  // every request gets a ticket; only the newest ticket of its kind may write state
  const histTicket = useRef(0);
  const snapTicket = useRef(0);
  const cmpTicket = useRef(0);
  const latestTicket = useRef(0);

  // a different project (or source filter / retry) clears everything and reloads
  useEffect(() => {
    const ticket = ++histTicket.current;
    snapTicket.current++;
    cmpTicket.current++;
    setPoints(null); setSelectedId(null); setSnapshot(null); setSnapError(null);
    setAId(''); setBId(''); setCompare(null); setCmpError(null); setError(null);
    setAffectedUnavailable(false);
    setLoading(true);
    coverageHistoryApi.getHistoryWithAvailability(projectId, { source: appliedSource })
      .then((result) => { if (ticket === histTicket.current) { setPoints(result.points); setAffectedUnavailable(result.affected_unavailable); } })
      .catch((e) => { if (ticket === histTicket.current) setError(toProblem(e)); })
      .finally(() => { if (ticket === histTicket.current) setLoading(false); });
  }, [projectId, appliedSource, reload]);

  const ordered = useMemo(() => sortByTime(points ?? []), [points]);
  const latest = ordered.length ? ordered[ordered.length - 1] : null;
  const previous = ordered.length > 1 ? ordered[ordered.length - 2] : null;
  const latestId = latest?.snapshot_id ?? null;

  useEffect(() => {
    const ticket = ++latestTicket.current;
    setLatestSnap(null); setLatestError(null);
    if (!latestId) { setLatestLoading(false); return; }
    setLatestLoading(true);
    coverageHistoryApi.getSnapshot(projectId, latestId)
      .then((s) => { if (ticket === latestTicket.current) setLatestSnap(s); })
      .catch((e) => { if (ticket === latestTicket.current) setLatestError(toProblem(e)); })
      .finally(() => { if (ticket === latestTicket.current) setLatestLoading(false); });
  }, [projectId, latestId]);

  const belowTarget = latestSnap ? latestSnap.files.filter((f) => f.line_pct !== null && f.line_pct < COVERAGE_TARGET).length : 0;
  const selectLatestAgain = () => {
    if (!latestId) return;
    const ticket = ++latestTicket.current;
    setLatestError(null); setLatestLoading(true);
    coverageHistoryApi.getSnapshot(projectId, latestId)
      .then((sn) => { if (ticket === latestTicket.current) setLatestSnap(sn); })
      .catch((e) => { if (ticket === latestTicket.current) setLatestError(toProblem(e)); })
      .finally(() => { if (ticket === latestTicket.current) setLatestLoading(false); });
  };

  const selectPoint = useCallback((id: string) => {
    const ticket = ++snapTicket.current;
    setSelectedId(id); setSnapshot(null); setSnapError(null); setSnapLoading(true);
    coverageHistoryApi.getSnapshot(projectId, id)
      .then((s) => { if (ticket === snapTicket.current) setSnapshot(s); })
      .catch((e) => { if (ticket === snapTicket.current) setSnapError(toProblem(e)); })
      .finally(() => { if (ticket === snapTicket.current) setSnapLoading(false); });
  }, [projectId]);

  const runCompare = () => {
    if (!aId || !bId) return;
    const ticket = ++cmpTicket.current;
    setCompare(null); setCmpError(null); setCmpLoading(true);
    coverageHistoryApi.compare(projectId, aId, bId)
      .then((c) => { if (ticket === cmpTicket.current) setCompare(c); })
      .catch((e) => { if (ticket === cmpTicket.current) setCmpError(toProblem(e)); })
      .finally(() => { if (ticket === cmpTicket.current) setCmpLoading(false); });
  };

  const pointLabel = (p: CoveragePoint) => `v${p.version} · ${formatWhen(p.timestamp, language)}`;
  const noAccess = error?.status === 403;
  const provenance = (value: string) => {
    const labels: Record<string, [string, string]> = { full: ['Full measurement', 'قياس كامل'], subset: ['Subset measurement', 'قياس جزئي'], carried_forward: ['Carried forward', 'منقول من إصدار سابق'] };
    return labels[value]?.[language === 'ar' ? 1 : 0] ?? label('cov', value);
  };

  return (
    <div className="tp-cov">
      <p className="tp-muted tp-intro">{t('cov.subtitle')}</p>
      <button type="button" className="tp-btn tp-btn--ghost tp-btn--sm" aria-expanded={showAffected} onClick={() => setShowAffected(!showAffected)}><GitBranch size={16} />{language === 'ar' ? 'تشغيلات GitHub التلقائية' : 'Automatic GitHub runs'}</button>
      {showAffected && <AffectedRunsPanel key={projectId} projectId={projectId} />}

      <form className="tp-cov-filter" onSubmit={(e) => { e.preventDefault(); setAppliedSource(source.trim()); }}>
        <input className="tp-input" value={source} onChange={(e) => setSource(e.target.value)} placeholder={t('cov.sourcePlaceholder')} aria-label={t('cov.source')} />
        <button type="submit" className="tp-btn tp-btn--ghost tp-btn--sm">{t('cov.filter')}</button>
        {appliedSource && (
          <button type="button" className="tp-link" onClick={() => { setSource(''); setAppliedSource(''); }}>{t('cov.clearFilter')}</button>
        )}
      </form>

      {loading && <div className="tp-muted tp-row tp-pad"><Loader2 size={16} className="tp-spin" /> {t('common.loading')}</div>}
      {affectedUnavailable && <div className="tp-alert tp-alert--error" role="status"><div className="tp-alert-body">{language === 'ar' ? 'نتائج الاختبارات المتأثرة غير متاحة مؤقتاً. يعرض الرسم التغطية اليدوية فقط.' : 'Affected-test results are temporarily unavailable. The chart shows manual coverage only.'}</div><button type="button" className="tp-btn tp-btn--ghost tp-btn--sm" onClick={() => setReload((value) => value + 1)}>{t('common.retry')}</button></div>}

      {noAccess && <div className="tp-alert tp-alert--error" role="alert"><div className="tp-alert-body">{t('cov.noAccess')}</div></div>}
      {!noAccess && <ErrorBanner problem={error} onRetry={error?.status === 0 || (error?.status ?? 0) >= 500 ? () => setReload((n) => n + 1) : undefined} />}

      {points && points.length === 0 && (
        <div className="tp-emptyblock">
          <LineChart size={34} className="tp-muted" />
          <h3>{t('cov.empty.title')}</h3>
          <p className="tp-muted">{appliedSource ? t('cov.empty.filtered') : t('cov.empty.text')}</p>
        </div>
      )}

      {points && points.length > 0 && (
        <>
          <div className="tp-kpis">
            <KpiCard
              label={t('cov.kpi.line')}
              value={pct(latest?.line_pct)}
              tone={coverageTone(latest?.line_pct)}
              hint={latest ? <>v{latest.version} · {previous ? <DeltaBadge delta={latest.line_pct !== null && previous.line_pct !== null ? latest.line_pct - previous.line_pct : null} unit={t('cov.kpi.pp')} /> : t('cov.kpi.noPrev')}</> : undefined}
            />
            <KpiCard
              label={t('cov.kpi.branch')}
              value={pct(latest?.branch_pct)}
              tone={coverageTone(latest?.branch_pct)}
              hint={latest ? <>v{latest.version} · {previous ? <DeltaBadge delta={latest.branch_pct !== null && previous.branch_pct !== null ? latest.branch_pct - previous.branch_pct : null} unit={t('cov.kpi.pp')} /> : t('cov.kpi.noPrev')}</> : undefined}
            />
            <KpiCard
              label={t('cov.kpi.below', { n: COVERAGE_TARGET })}
              value={latestSnap ? String(belowTarget) : latestLoading ? '…' : DASH}
              tone={latestSnap ? (belowTarget === 0 ? 'ok' : 'warn') : 'none'}
              hint={latestSnap ? t('cov.kpi.ofFiles', { n: latestSnap.files.length }) : undefined}
            />
            <KpiCard label={t('cov.kpi.snapshots')} value={String(ordered.length)} hint={latest ? t('cov.kpi.latestAt', { when: formatWhen(latest.timestamp, language) }) : undefined} />
          </div>

          <section className="tp-cov-card">
            <h3 className="tp-cov-h">{t('cov.trend')}</h3>
            <div className="tp-cov-legend tp-small">
              <span><i className="tp-cov-key tp-cov-key--line" />{t('cov.line')}</span>
              <span><i className="tp-cov-key tp-cov-key--branch" />{t('cov.branch')}</span>
            </div>
            <TrendChart points={ordered} selectedId={selectedId} onSelect={selectPoint} lineLabel={t('cov.line')} branchLabel={t('cov.branch')} targetLabel={t('cov.targetLine', { n: COVERAGE_TARGET })} ariaLabel={t('cov.chartLabel')} />
            <p className="tp-muted tp-small">{t('cov.chartHint')}</p>
          </section>

          <section className="tp-cov-card">
            <div className="tp-cov-cardhead">
              <h3 className="tp-cov-h">{t('cov.files.title', { v: latest ? latest.version : '' })}</h3>
              <div className="tp-seg" role="group" aria-label={t('cov.metric')}>
                <button type="button" className={`tp-seg-btn ${metric === 'line' ? 'is-on' : ''}`} aria-pressed={metric === 'line'} onClick={() => setMetric('line')}>{t('cov.line')}</button>
                <button type="button" className={`tp-seg-btn ${metric === 'branch' ? 'is-on' : ''}`} aria-pressed={metric === 'branch'} onClick={() => setMetric('branch')}>{t('cov.branch')}</button>
              </div>
            </div>
            {latestLoading && <div className="tp-muted tp-row"><Loader2 size={16} className="tp-spin" /> {t('common.loading')}</div>}
            <ErrorBanner problem={latestError} onRetry={latestError && latestError.status !== 404 && latestId ? () => selectLatestAgain() : undefined} />
            {latestSnap && (latestSnap.files.length === 0
              ? <div className="tp-empty">{t('cov.noFiles')}</div>
              : <FileBars files={latestSnap.files} metric={metric} unmeasuredLabel={t('cov.files.unmeasured')} />)}
            <p className="tp-muted tp-small">{t('cov.files.legend', { n: COVERAGE_TARGET })}</p>
          </section>

          <div className="tp-tablewrap">
            <table className="tp-table">
              <thead>
                <tr>
                  <th>{t('cov.version')}</th><th>{t('cov.time')}</th><th>{t('cov.line')}</th><th>{t('cov.branch')}</th><th>{t('cov.source')}</th><th>{t('cov.commit')}</th><th />
                </tr>
              </thead>
              <tbody>
                {points.map((p) => (
                  <tr key={p.snapshot_id} className={selectedId === p.snapshot_id ? 'tp-row-selected' : undefined}>
                    <td>v{p.version}</td>
                    <td>{formatWhen(p.timestamp, language)}</td>
                    <td>{pct(p.line_pct)}</td>
                    <td>{pct(p.branch_pct)}</td>
                    <td>{p.source || DASH}{p.provenance && <span className="tp-chip">{provenance(p.provenance)}</span>}{p.partial && <span className="tp-chip" title={t('cov.partialHint')}>{t('cov.partial')}</span>}</td>
                    <td>{p.commit ? <code>{p.commit.slice(0, 10)}</code> : DASH}</td>
                    <td><button type="button" className="tp-btn tp-btn--ghost tp-btn--sm" onClick={() => selectPoint(p.snapshot_id)}>{t('cov.details')}</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {selectedId && (
            <section className="tp-cov-card" aria-live="polite">
              <h3 className="tp-cov-h">{t('cov.snapshot')}</h3>
              {snapLoading && <div className="tp-muted tp-row"><Loader2 size={16} className="tp-spin" /> {t('common.loading')}</div>}
              <ErrorBanner problem={snapError} onRetry={snapError && snapError.status !== 404 ? () => selectPoint(selectedId) : undefined} />
              {snapError?.status === 404 && <div className="tp-muted tp-small">{t('cov.snapshotGone')}</div>}
              {snapshot && (
                <>
                  <div className="tp-cov-totals">
                    <div><span className="tp-muted tp-small">{t('cov.line')}</span><strong>{pct(snapshot.line_pct)}</strong></div>
                    <div><span className="tp-muted tp-small">{t('cov.branch')}</span><strong>{pct(snapshot.branch_pct)}</strong></div>
                    <div><span className="tp-muted tp-small">{t('cov.time')}</span><strong>{formatWhen(snapshot.timestamp, language)}</strong></div>
                    <div><span className="tp-muted tp-small">{t('cov.source')}</span><strong>{snapshot.source || DASH}{snapshot.provenance && ` · ${provenance(snapshot.provenance)}`}</strong></div>
                    {snapshot.commit && <div><span className="tp-muted tp-small">{t('cov.commit')}</span><code>{snapshot.commit}</code></div>}
                  </div>
                  {snapshot.partial && <div className="tp-muted tp-small">{t('cov.partialHint')}</div>}
                  {snapshot.files.length === 0 ? (
                    <div className="tp-empty">{t('cov.noFiles')}</div>
                  ) : (
                    <div className="tp-tablewrap">
                      <table className="tp-table">
                        <thead><tr><th>{t('coverage.file')}</th><th>{t('cov.line')}</th><th>{t('cov.branch')}</th></tr></thead>
                        <tbody>
                          {snapshot.files.map((f) => (
                            <tr key={f.path}><td><span className="tp-filepath" title={f.path}>{f.path}</span>{f.provenance && <span className="tp-chip">{provenance(f.provenance)}</span>}</td><td>{pct(f.line_pct)}</td><td>{pct(f.branch_pct)}</td></tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </>
              )}
            </section>
          )}

          <section className="tp-cov-card">
            <h3 className="tp-cov-h"><GitCompare size={16} /> {t('cov.compare')}</h3>
            {points.length < 2 ? (
              <div className="tp-muted tp-small">{t('cov.needTwo')}</div>
            ) : (
              <div className="tp-cov-pick">
                <label className="tp-small">{t('cov.baseline')}
                  <select className="tp-input" value={aId} onChange={(e) => { setAId(e.target.value); setCompare(null); }}>
                    <option value="">{DASH}</option>
                    {points.map((p) => <option key={p.snapshot_id} value={p.snapshot_id}>{pointLabel(p)}</option>)}
                  </select>
                </label>
                <label className="tp-small">{t('cov.target')}
                  <select className="tp-input" value={bId} onChange={(e) => { setBId(e.target.value); setCompare(null); }}>
                    <option value="">{DASH}</option>
                    {points.map((p) => <option key={p.snapshot_id} value={p.snapshot_id}>{pointLabel(p)}</option>)}
                  </select>
                </label>
                <button type="button" className="tp-btn tp-btn--primary tp-btn--sm" disabled={!aId || !bId || cmpLoading} onClick={runCompare}>
                  {cmpLoading ? <Loader2 size={14} className="tp-spin" /> : <GitCompare size={14} />} {t('cov.compareBtn')}
                </button>
              </div>
            )}
            <ErrorBanner problem={cmpError} onRetry={cmpError && cmpError.status !== 404 && cmpError.status !== 400 ? runCompare : undefined} />
            {compare && (
              <>
                <div className="tp-cov-summary">
                  {(['improved', 'regressed', 'unchanged', 'added', 'removed'] as const).map((k) => (
                    <span key={k} className={`tp-chip tp-cov-st tp-cov-st--${k}`}>{label('cov', k)}: {compare.summary[k]}</span>
                  ))}
                </div>
                <p className="tp-muted tp-small">{t('cov.deltaNote')}</p>
                {compare.files.length > 0 && (
                  <div className="tp-cov-cardhead">
                    <h4 className="tp-cov-h">{t('cov.delta.title')}</h4>
                    <div className="tp-seg" role="group" aria-label={t('cov.metric')}>
                      <button type="button" className={`tp-seg-btn ${metric === 'line' ? 'is-on' : ''}`} aria-pressed={metric === 'line'} onClick={() => setMetric('line')}>{t('cov.line')}</button>
                      <button type="button" className={`tp-seg-btn ${metric === 'branch' ? 'is-on' : ''}`} aria-pressed={metric === 'branch'} onClick={() => setMetric('branch')}>{t('cov.branch')}</button>
                    </div>
                  </div>
                )}
                {compare.files.length > 0 && <DeltaBars files={compare.files} metric={metric} statusLabel={(st) => label('cov', st)} />}
                {compare.files.length === 0 ? (
                  <div className="tp-empty">{t('cov.noFiles')}</div>
                ) : (
                  <div className="tp-tablewrap">
                    <table className="tp-table">
                      <thead><tr><th>{t('coverage.file')}</th><th>{t('cov.lineDelta')}</th><th>{t('cov.branchDelta')}</th><th>{t('cov.status')}</th></tr></thead>
                      <tbody>
                        {compare.files.map((f) => (
                          <tr key={f.path}>
                            <td><span className="tp-filepath" title={f.path}>{f.path}</span></td>
                            <td>{signed(f.line_delta)}</td>
                            <td>{signed(f.branch_delta)}</td>
                            <td><span className={`tp-chip tp-cov-st tp-cov-st--${f.status}`}>{label('cov', String(f.status))}</span>{(f.before_provenance || f.after_provenance) && <div className="tp-muted tp-small">{f.before_provenance ? provenance(f.before_provenance) : DASH} → {f.after_provenance ? provenance(f.after_provenance) : DASH}</div>}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}
          </section>
        </>
      )}
    </div>
  );
};

export default CoverageHistoryView;
