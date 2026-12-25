/**
 * components/Tests/SubsetRuns.tsx
 * S6 "re-run selected tests" (spec 006, contracts/api.md):
 *   POST /jobs/{id}/runs/            { mode: "subset", record_ids }  -> 202 { run_id, status: "queued" }
 *   GET  /jobs/{id}/runs/{run_id}/   -> status queued | running | completed | failed, results.records[...]
 * Only completed / completed_with_issues jobs accept it, and only ready records can be selected. Every submission
 * is its own run and runs can overlap; there is no list route, so the run ids started in this browser session are
 * remembered here (in memory) and each one is read by its id.
 */
import React, { useEffect, useRef, useState } from 'react';
import { Loader2, Play } from 'lucide-react';
import { testsApi, toProblem } from '../../services/testsApi.service';
import { useTestsT } from '../../locales/testsTranslations';
import { isTerminalSubsetRun, type ApiProblem, type SubsetRun } from '../../types/tests';
import { StatusBadge } from './badges';
import ErrorBanner from './ErrorBanner';

/** run ids started from this browser, per job; survives switching tabs inside the job view */
const startedRuns = new Map<string, string[]>();

const POLL_MS = 2000;

const SubsetRunCard: React.FC<{ jobId: string; runId: string }> = ({ jobId, runId }) => {
  const { t } = useTestsT();
  const [run, setRun] = useState<SubsetRun | null>(null);
  const [problem, setProblem] = useState<ApiProblem | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const tick = async () => {
      try {
        const r = await testsApi.getSubsetRun(jobId, runId);
        if (cancelled) return;
        setRun(r);
        setProblem(null);
        if (!isTerminalSubsetRun(r.status)) timer = window.setTimeout(tick, POLL_MS);
      } catch (e) {
        if (cancelled) return;
        const p = toProblem(e);
        setProblem(p);
        // 404 = no such run for this job: stop. Other errors (network, 5xx): keep trying.
        if (p.status !== 404) timer = window.setTimeout(tick, POLL_MS * 2);
      }
    };
    void tick();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [jobId, runId]);

  return (
    <div className="tp-subrun">
      <div className="tp-row">
        <span className="tp-muted tp-small">{t('subset.run')}</span>
        <code className="tp-mono" title={runId}>{runId}</code>
        {run && <StatusBadge status={run.status} />}
        {run && <span className="tp-muted tp-small">{t('subset.tests', { n: run.record_ids.length })}</span>}
      </div>

      <ErrorBanner problem={problem} />

      {run?.error && (
        <div className="tp-alert tp-alert--error" role="alert">
          <div className="tp-alert-body">
            <div>{(() => { const k = `err.${run.error.code}`; const s = t(k as Parameters<typeof t>[0]); return s === k ? run.error.message || t('err.unknown') : s; })()}</div>
            <div className="tp-alert-meta"><code>{run.error.code}</code></div>
          </div>
        </div>
      )}

      {run?.results && (
        <div className="tp-tablewrap">
          <table className="tp-table">
            <thead>
              <tr>
                <th>{t('subset.col.test')}</th>
                <th>{t('subset.col.passed')}</th>
                <th>{t('subset.col.failed')}</th>
                <th>{t('subset.col.errors')}</th>
                <th>{t('subset.col.skipped')}</th>
              </tr>
            </thead>
            <tbody>
              {run.results.records.map((r) => (
                <tr key={r.record_id}>
                  <td><span className="tp-mono" title={`sha256 ${r.test_sha256}`}>{r.record_id}</span></td>
                  <td>{r.passed}</td>
                  <td className={r.failed > 0 ? 'tp-bad' : undefined}>{r.failed}</td>
                  <td className={r.errors > 0 ? 'tp-bad' : undefined}>{r.errors}</td>
                  <td>{r.skipped}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

interface Props {
  jobId: string;
  /** job status: only completed / completed_with_issues accept subset runs */
  jobStatus: string;
  /** ready records the user ticked */
  selected: string[];
  onStarted: () => void;
}

const SubsetRunsPanel: React.FC<Props> = ({ jobId, jobStatus, selected, onStarted }) => {
  const { t } = useTestsT();
  const eligible = jobStatus === 'completed' || jobStatus === 'completed_with_issues';
  const [runIds, setRunIds] = useState<string[]>(() => startedRuns.get(jobId) ?? []);
  const [starting, setStarting] = useState(false);
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  const start = async () => {
    setStarting(true);
    setProblem(null);
    try {
      const run = await testsApi.createSubsetRun(jobId, selected);
      const next = [run.run_id, ...(startedRuns.get(jobId) ?? [])];
      startedRuns.set(jobId, next);
      if (alive.current) setRunIds(next);
      onStarted();
    } catch (e) {
      if (alive.current) setProblem(toProblem(e));
    } finally {
      if (alive.current) setStarting(false);
    }
  };

  const reason = problem && typeof problem.details.reason === 'string' ? problem.details.reason : null;

  return (
    <div className="tp-subset">
      <div className="tp-row">
        <button type="button" className="tp-btn tp-btn--primary tp-btn--sm" disabled={!eligible || selected.length === 0 || starting} onClick={start}>
          {starting ? <Loader2 size={14} className="tp-spin" /> : <Play size={14} />}
          {t('subset.start', { n: selected.length })}
        </button>
        <span className="tp-muted tp-small">{eligible ? t('subset.hint') : t('subset.notEligible')}</span>
      </div>

      <ErrorBanner problem={problem} onDismiss={() => setProblem(null)} />
      {reason && (() => { const k = `subset.reason.${reason}`; const s = t(k as Parameters<typeof t>[0]); return s === k ? null : <div className="tp-muted tp-small">{s}</div>; })()}

      {runIds.length > 0 && (
        <div className="tp-subruns">
          <div className="tp-small"><strong>{t('subset.runs')}</strong></div>
          {runIds.map((id) => <SubsetRunCard key={id} jobId={jobId} runId={id} />)}
        </div>
      )}
    </div>
  );
};

export default SubsetRunsPanel;