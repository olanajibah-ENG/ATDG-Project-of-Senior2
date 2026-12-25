import { useCallback, useEffect, useRef, useState } from 'react';
import { ChevronRight, GitBranch, Loader2, RefreshCw } from 'lucide-react';
import { f4Api, type F4Attempt, type F4Result } from '../../services/f4Api.service';
import { toProblem } from '../../services/testsApi.service';
import type { ApiProblem } from '../../types/tests';
import { useTestsT } from '../../locales/testsTranslations';
import { formatWhen } from './format';
import ErrorBanner from './ErrorBanner';
import './AffectedRunsPanel.css';

const active = (status: string) => status === 'running' || status === 'recovery_pending';

const AffectedRunsPanel = ({ projectId }: { projectId: string }) => {
  const { language, label } = useTestsT();
  const ar = language === 'ar';
  const tr = (en: string, arabic: string) => ar ? arabic : en;
  const [runs, setRuns] = useState<F4Attempt[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiProblem | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [attempts, setAttempts] = useState<F4Attempt[]>([]);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<ApiProblem | null>(null);
  const listTicket = useRef(0);
  const detailTicket = useRef(0);

  const loadRuns = useCallback(async (background = false) => {
    const request = ++listTicket.current;
    if (!background) setLoading(true);
    setError(null);
    try {
      const current = await f4Api.listRuns(projectId);
      if (request === listTicket.current) setRuns(current);
    } catch (e) {
      if (request === listTicket.current) setError(toProblem(e));
    } finally {
      if (request === listTicket.current) setLoading(false);
    }
  }, [projectId]);

  const loadDetail = useCallback(async (id: string, background = false) => {
    const request = ++detailTicket.current;
    if (!background) { setAttempts([]); setDetailLoading(true); }
    setDetailError(null);
    try {
      const current = await f4Api.getRun(projectId, id);
      if (request === detailTicket.current) setAttempts(current);
    } catch (e) {
      if (request === detailTicket.current) setDetailError(toProblem(e));
    } finally {
      if (request === detailTicket.current) setDetailLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    setRuns([]); setSelected(null); setAttempts([]);
    void loadRuns();
    return () => { listTicket.current++; detailTicket.current++; };
  }, [loadRuns]);

  const hasActiveRun = runs.some((run) => active(run.run_status));
  useEffect(() => {
    if (!hasActiveRun) return;
    const timer = window.setInterval(() => {
      void loadRuns(true);
      if (selected) void loadDetail(selected, true);
    }, 10000);
    return () => window.clearInterval(timer);
  }, [hasActiveRun, loadRuns, loadDetail, selected]);

  const statusLabel = (status: string) => {
    if (status === 'recovery_pending') return tr('Waiting for recovery', 'بانتظار الاستعادة');
    return label('status', status);
  };

  const resultsView = (result: F4Result, index: number) => {
    const outcomes = result.history?.[result.history.length - 1]?.outcomes ?? [];
    const totals = outcomes.reduce((sum, row) => ({ passed: sum.passed + row.passed, failed: sum.failed + row.failed,
      errors: sum.errors + row.errors, skipped: sum.skipped + row.skipped }), { passed: 0, failed: 0, errors: 0, skipped: 0 });
    const reasons = result.fallback_reasons ?? [];
    const exclusions = [...(result.excluded_records ?? []), ...(result.selection_exclusions ?? [])];
    const skipped = result.generation?.skipped_levels ?? [];
    return <div key={index} className="f4-run-result">
      <div className="f4-run-metrics">
        <span><small>{tr('Execution', 'التنفيذ')}</small><strong>{result.mode === 'full' ? tr('Full suite', 'المجموعة الكاملة') : result.mode === 'subset' ? tr('Affected subset', 'المجموعة المتأثرة') : '—'}</strong></span>
        <span><small>{tr('Affected units', 'الوحدات المتأثرة')}</small><strong>{result.impact?.affected_units?.length ?? '—'}</strong></span>
        <span><small>{tr('Selected tests', 'الاختبارات المختارة')}</small><strong>{result.selected_records?.length ?? '—'}</strong></span>
        <span><small>{tr('Official line coverage', 'تغطية الأسطر الرسمية')}</small><strong>{result.snapshot && result.coverage?.totals?.line_pct != null ? `${result.coverage.totals.line_pct.toFixed(1)}%` : '—'}</strong></span>
      </div>
      {result.snapshot ? <p className="f4-run-published">{tr('Official snapshot published', 'نُشرت snapshot رسمية')} <code>{result.snapshot.snapshot_id}</code></p> : <p className="tp-muted tp-small">{tr('No official snapshot was published for this result.', 'لم تُنشر snapshot رسمية لهذه النتيجة.')}</p>}
      {result.reason && <p className="tp-small">{label('reason', result.reason)}</p>}
      {reasons.length > 0 && <p className="tp-small">{tr('Fallback reasons', 'أسباب التشغيل الكامل')}: {reasons.map((reason) => label('reason', reason)).join(' · ')}</p>}
      {outcomes.length > 0 && <p className="tp-small">{tr('Latest sandbox measurement', 'آخر قياس للحاوية')}: {totals.passed} {tr('passed', 'ناجح')} · {totals.failed} {tr('failed', 'فاشل')} · {totals.errors} {tr('errors', 'أخطاء')} · {totals.skipped} {tr('skipped', 'متخطّى')}</p>}
      {!!result.impact?.affected_units?.length && <details><summary>{tr('Affected units', 'الوحدات المتأثرة')}</summary><ul className="f4-run-list">{result.impact.affected_units.map((unit) => <li key={unit}><code>{unit}</code></li>)}</ul></details>}
      {!!result.selected_records?.length && <details><summary>{tr('Selected records', 'السجلات المختارة')}</summary><ul className="f4-run-list">{result.selected_records.map((record, i) => <li key={`${record.record_id}-${i}`}><code>{record.unit_id || record.record_id}</code> · {record.level} {record.origin_version != null && `· v${record.origin_version}`}</li>)}</ul></details>}
      {exclusions.length > 0 && <details><summary>{tr('Excluded and obsolete records', 'السجلات المستبعدة والقديمة')} ({exclusions.length})</summary><ul className="f4-run-list">{exclusions.map((record, i) => <li key={`${record.record_id}-${i}`}><code>{record.unit_id || record.record_id}</code> · {label('reason', record.reason || '')}</li>)}</ul></details>}
      {result.generation && <details><summary>{tr('Generation', 'التوليد')} ({result.generation.generated_records?.length ?? 0}/{result.generation.candidates?.length ?? 0})</summary>
        {skipped.length ? <ul className="f4-run-list">{skipped.map((record, i) => <li key={`${record.unit_id}-${record.level}-${i}`}><code>{record.unit_id}</code> · {record.level} · {label('reason', record.reason || '')}{record.reason_detail && ` (${label('reason', record.reason_detail)})`}</li>)}</ul> : <p className="tp-muted tp-small">{tr('No generation skips reported.', 'لا توجد مستويات توليد متخطّاة.')}</p>}
      </details>}
    </div>;
  };

  return <section className="tp-cov-card f4-runs-panel">
    <header className="f4-run-header"><h3 className="tp-cov-h"><GitBranch size={17} /> {tr('Automatic GitHub runs', 'تشغيلات GitHub التلقائية')}</h3>
      <button type="button" className="tp-btn tp-btn--ghost tp-btn--sm" disabled={loading} onClick={() => { void loadRuns(); if (selected) void loadDetail(selected, true); }}><RefreshCw size={14} />{tr('Refresh', 'تحديث')}</button></header>
    {loading && <div className="tp-muted tp-row"><Loader2 className="tp-spin" size={15} />{tr('Loading runs…', 'جارٍ تحميل التشغيلات…')}</div>}
    {error && <ErrorBanner problem={error} onRetry={() => void loadRuns()} />}
    {!loading && !error && !runs.length && <div className="tp-empty">{tr('No automatic runs for this project yet.', 'لا توجد تشغيلات تلقائية لهذا المشروع بعد.')}</div>}
    {!error && runs.length > 0 && <div className="f4-run-items">
      {runs.map((run) => <button key={run.run_id} type="button" className={`f4-run-row ${selected === run.run_id ? 'is-selected' : ''}`} onClick={() => { setSelected(run.run_id); void loadDetail(run.run_id); }} aria-pressed={selected === run.run_id}>
        <span className="f4-run-row-main"><code title={run.head_commit}>{run.head_commit.slice(0, 10)}</code><span>{run.tracked_ref.replace('refs/heads/', '')} · {run.head_version == null ? '—' : `v${run.head_version}`} · {formatWhen(run.attempt_started_at, language)}</span></span>
        <span className={`f4-run-status f4-run-status--${run.run_status}`}>{statusLabel(run.run_status)}</span><ChevronRight size={16} />
      </button>)}
    </div>}
    {selected && !error && <div className="f4-run-detail">
      {detailLoading && <div className="tp-muted tp-row"><Loader2 className="tp-spin" size={15} />{tr('Loading attempt details…', 'جارٍ تحميل تفاصيل المحاولة…')}</div>}
      {detailError && <ErrorBanner problem={detailError} onRetry={() => void loadDetail(selected)} />}
      {!detailError && attempts.map((attempt) => <section key={attempt.attempt_number} className="f4-run-attempt">
        <header className="f4-run-header"><strong>{tr('Attempt', 'المحاولة')} {attempt.attempt_number}</strong><span>{statusLabel(attempt.attempt_status)}</span></header>
        <p className="tp-small tp-muted">{tr('Head', 'الرأس')} <code>{attempt.head_commit}</code> {attempt.base_commit && <>{tr('Baseline', 'الأساس')} <code>{attempt.base_commit}</code></>}</p>
        {attempt.attempt_reason && <p className="tp-small">{label('reason', attempt.attempt_reason)}</p>}
        {attempt.recovery_deadline && <p className="tp-small">{tr('Recovery deadline', 'مهلة الاستعادة')}: {formatWhen(attempt.recovery_deadline, language)}</p>}
        {attempt.results?.length ? attempt.results.map(resultsView) : <p className="tp-muted tp-small">{tr('No committed results yet.', 'لا توجد نتائج مثبتة بعد.')}</p>}
      </section>)}
    </div>}
  </section>;
};

export default AffectedRunsPanel;
