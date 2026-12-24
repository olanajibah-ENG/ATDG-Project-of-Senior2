/**
 * FrontendRunDetailsPage.tsx   route:  /dashboard/frontend-tests/projects/:project_id/runs/:run_id
 * Run details: polls GET .../frontend-runs/{run_id} every 2 s while queued / running, then shows the report
 * of its mode (smoke pages, scenario steps, observe forms).
 *   - polling stops on a final status, on 401 / 403 / 404, after 3 failed reads in a row, and on unmount
 *   - it pauses while the browser tab is hidden and resumes on focus
 *   - screenshots / trace are authenticated blobs; 410 (or artifacts_expired) shows a banner instead
 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { Download, Info, Loader2 } from 'lucide-react';
import FtLayout from './components/FrontendTests/FtLayout';
import { downloadBlob, FullPageState, Lightbox, Loading, ProblemBanner, StatusBadge } from './components/FrontendTests/FtCommon';
import { ObserveResult, ScenarioResults, SmokeReport, SummaryCounters } from './components/FrontendTests/RunReport';
import { useFtT } from './locales/frontendTestsTranslations';
import frontendTestsApi from './services/frontendTestsApi.service';
import { FT_ROUTES, formatBytes, formatDateTime } from './services/frontendTestsUtils';
import { FtProblem, isTerminal, type RunDetail } from './types/frontendTests';

const POLL_MS = 2000;
const MAX_READ_FAILURES = 3;

const FrontendRunDetailsPage: React.FC = () => {
  const { project_id = '', run_id = '' } = useParams<{ project_id: string; run_id: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const { t, label, language } = useFtT();
  const navState = (location.state ?? {}) as { initial?: RunDetail | null; projectName?: string };

  const [run, setRun] = useState<RunDetail | null>(navState.initial ?? null);
  const [problem, setProblem] = useState<FtProblem | null>(null);
  const [expiredFlag, setExpiredFlag] = useState(false);
  const [lightbox, setLightbox] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [projectName, setProjectName] = useState<string | null>(navState.projectName ?? null);

  useEffect(() => {
    if (projectName) return;
    let cancelled = false;
    void frontendTestsApi.getProjectName(project_id).then((n) => { if (!cancelled) setProjectName(n); });
    return () => { cancelled = true; };
  }, [project_id, projectName]);

  // ── polling ───────────────────────────────────────────────────────────────
  const initialTerminal = useRef(!!navState.initial && isTerminal(navState.initial.status));
  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    let failures = 0;
    let waitingForFocus = false;

    const schedule = (ms: number) => {
      timer = window.setTimeout(() => {
        if (document.hidden) { waitingForFocus = true; return; }
        void tick();
      }, ms);
    };

    const tick = async () => {
      try {
        const r = await frontendTestsApi.getRun(project_id, run_id);
        if (cancelled) return;
        failures = 0;
        setRun(r);
        setProblem(null);
        if (!isTerminal(r.status)) schedule(POLL_MS);
      } catch (e) {
        if (cancelled) return;
        const p = e as FtProblem;
        setProblem(p);
        if ([401, 403, 404].includes(p.status)) return;
        if (++failures < MAX_READ_FAILURES) schedule(POLL_MS * failures);
      }
    };

    const onVisible = () => {
      if (!document.hidden && waitingForFocus) { waitingForFocus = false; void tick(); }
    };
    document.addEventListener('visibilitychange', onVisible);

    if (initialTerminal.current && reloadKey === 0) {
      // observe may already come back finished: nothing to poll
    } else {
      void tick();
    }
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [project_id, run_id, reloadKey]);

  // ── artifacts ─────────────────────────────────────────────────────────────
  const loadArtifact = useCallback((id: string) => frontendTestsApi.getArtifact(project_id, run_id, id), [project_id, run_id]);
  const onArtifactsExpired = useCallback(() => setExpiredFlag(true), []);
  const expired = expiredFlag || !!run?.artifacts_expired;

  const downloadTrace = async (id: string, viewport: string | null | undefined) => {
    setDownloading(id);
    try {
      downloadBlob(await loadArtifact(id), `trace-${run_id}-${viewport || 'run'}.zip`);
    } catch (e) {
      const p = e as FtProblem;
      if (p.status === 410) setExpiredFlag(true);
      else setProblem(p);
    } finally {
      setDownloading(null);
    }
  };

  // ── render ────────────────────────────────────────────────────────────────
  const name = projectName ?? project_id;
  const crumbs = [
    { label: t('layout.brand'), to: FT_ROUTES.projects },
    { label: name, to: FT_ROUTES.runs(project_id) },
    { label: run_id },
  ];

  if (problem && (problem.status === 403 || problem.status === 404)) {
    return (
      <FtLayout title={run_id} crumbs={crumbs}>
        <section className="ft-card">
          <FullPageState kind={problem.status === 403 ? 'forbidden' : 'not_found'} backTo={problem.status === 403 ? FT_ROUTES.projects : FT_ROUTES.runs(project_id)} backLabel={problem.status === 403 ? t('common.backToProjects') : t('common.backToRuns')} />
        </section>
      </FtLayout>
    );
  }

  if (!run) {
    return (
      <FtLayout title={run_id} crumbs={crumbs}>
        <ProblemBanner problem={problem} onRetry={() => setReloadKey((k) => k + 1)} />
        {!problem && <Loading />}
      </FtLayout>
    );
  }

  const active = !isTerminal(run.status);
  const canEditAndRerun = !active && (run.mode === 'smoke' ||
    (run.mode === 'scenario' && Boolean(run.scenario_steps?.length)));
  const traces = run.artifacts.filter((a) => a.type === 'trace');
  const meta = [
    label('mode', run.mode),
    run.mode === 'smoke' && run.crawl_depth != null ? t('details.crawlDepth', { n: run.crawl_depth }) : null,
    run.viewports.map((v) => label('viewport', v)).join(', '),
    `${formatDateTime(run.started_at ?? run.created_at, language, true)} - ${run.finished_at ? formatDateTime(run.finished_at, language, true) : '...'}`,
  ].filter(Boolean).join(' | ');

  return (
    <FtLayout
      title={run.target_url}
      subtitle={meta}
      crumbs={crumbs}
      actions={
        <>
          <StatusBadge status={run.status} />
          {canEditAndRerun && (
            <button
              type="button"
              className="ft-btn ft-btn--ghost ft-btn--sm"
              onClick={() => navigate(`${FT_ROUTES.newRun}?project=${encodeURIComponent(project_id)}`, {
                state: {
                  mode: run.mode,
                  targetUrl: run.target_url,
                  steps: run.scenario_steps,
                  viewports: run.viewports,
                  crawlDepth: run.crawl_depth,
                  allowSubmit: run.allow_submit,
                },
              })}
            >
              {t('details.editAndRerun')}
            </button>
          )}
        </>
      }
    >
      <ProblemBanner problem={problem} onRetry={() => setReloadKey((k) => k + 1)} />

      {active && (
        <div className="ft-note ft-note--busy" role="status">
          <Loader2 size={16} className="ft-spin" /> {run.status === 'queued' ? t('details.queued') : t('details.running')}
        </div>
      )}

      {run.error && (run.status === 'failed' || run.status === 'environment_error') && (
        <div className="ft-note ft-note--failed" role="alert">
          <strong>{label('status', run.status)}</strong>: {run.error.message || run.error.code}
          <code className="ft-small"> {run.error.code}</code>
        </div>
      )}

      {expired && (
        <div className="ft-note ft-note--warn" role="status"><Info size={16} /> {t('details.expired')}</div>
      )}

      <SummaryCounters run={run} />

      {!expired && traces.length > 0 && (
        <div className="ft-actions">
          {traces.map((a) => (
            <button key={a.id} type="button" className="ft-btn ft-btn--ghost ft-btn--sm" disabled={downloading === a.id} onClick={() => downloadTrace(a.id, a.viewport)}>
              {downloading === a.id ? <Loader2 size={14} className="ft-spin" /> : <Download size={14} />}
              {t('details.downloadTrace')}{a.viewport ? ` (${label('viewport', a.viewport)})` : ''} {formatBytes(a.size_bytes)}
            </button>
          ))}
        </div>
      )}

      {run.mode === 'smoke' && (
        <SmokeReport run={run} loadArtifact={loadArtifact} onOpenImage={setLightbox} onArtifactsExpired={onArtifactsExpired} expired={expired} />
      )}
      {run.mode === 'scenario' && (
        <ScenarioResults run={run} loadArtifact={loadArtifact} onOpenImage={setLightbox} onArtifactsExpired={onArtifactsExpired} expired={expired} />
      )}
      {run.mode === 'observe' && (
        <ObserveResult
          run={run}
          onLoadSteps={() =>
            navigate(`${FT_ROUTES.newRun}?project=${encodeURIComponent(project_id)}`, { state: { mode: 'scenario', steps: run.suggested_steps, targetUrl: run.target_url } })
          }
        />
      )}

      <Lightbox src={lightbox} onClose={() => setLightbox(null)} />
    </FtLayout>
  );
};

export default FrontendRunDetailsPage;
