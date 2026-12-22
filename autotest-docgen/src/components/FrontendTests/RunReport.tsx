/**
 * components/FrontendTests/RunReport.tsx
 * The report parts of the Run details screen, one per mode:
 *   SmokeReport      pages x viewports, 8 checks per page, lazy screenshots
 *   ScenarioResults  step list, the failed step first and scrolled to
 *   ObserveResult    discovered forms + suggested steps (can be loaded into the Scenario builder)
 * Messages of checks and steps come from the target site: they are always shown as plain text (React escapes them).
 */
import React, { useEffect, useRef, useState } from 'react';
import { ChevronDown, ChevronRight, Sparkles } from 'lucide-react';
import { useFtT } from '../../locales/frontendTestsTranslations';
import { formatDuration } from '../../services/frontendTestsUtils';
import type { FtPage, RunDetail, ScenarioStep } from '../../types/frontendTests';
import { AuthBlobImage, CheckPill } from './FtCommon';

export type LoadArtifact = (artifactId: string) => Promise<Blob>;

interface ReportProps {
  run: RunDetail;
  loadArtifact: LoadArtifact;
  onOpenImage: (url: string) => void;
  onArtifactsExpired: () => void;
  /** screenshots and traces are gone (30 days): hide them */
  expired: boolean;
}

// ── counters ────────────────────────────────────────────────────────────────
export const SummaryCounters: React.FC<{ run: RunDetail }> = ({ run }) => {
  const { t } = useFtT();
  const s = run.summary;
  if (!s) return null;
  const items: [string, number | undefined, string][] =
    run.mode === 'smoke'
      ? [['counter.pages', s.pages, ''], ['counter.checks', s.checks_total, ''], ['counter.passed', s.passed, 'ok'], ['counter.failed', s.failed, 'bad']]
      : run.mode === 'scenario'
        ? [['counter.steps', s.steps_total, ''], ['counter.passed', s.passed, 'ok'], ['counter.failed', s.failed, 'bad'], ['counter.skipped', s.skipped, 'muted']]
        : [['counter.forms', s.forms, '']];
  return (
    <div className="ft-counters">
      {items.map(([key, value, tone]) => (
        <div key={key} className={`ft-counter ${tone ? `ft-counter--${tone}` : ''}`}>
          <div className="ft-counter-num">{value ?? '-'}</div>
          <div className="ft-counter-label">{t(key)}</div>
        </div>
      ))}
    </div>
  );
};

// ── smoke ───────────────────────────────────────────────────────────────────
const PageCard: React.FC<{ page: FtPage } & ReportProps> = ({ page, loadArtifact, onOpenImage, onArtifactsExpired, expired }) => {
  const { t, label } = useFtT();
  const failed = page.checks.filter((c) => c.status === 'failed').length;
  const [open, setOpen] = useState(failed > 0);
  return (
    <div className={`ft-pagecard ${failed > 0 ? 'has-failed' : ''}`}>
      <button type="button" className="ft-pagecard-head" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
        <span className="ft-mono ft-grow ft-ellipsis" dir="ltr" title={page.url}>{page.url}</span>
        <span className="ft-tag">{label('viewport', page.viewport)}</span>
        {page.http_status != null && <span className="ft-tag">HTTP {page.http_status}</span>}
        {page.load_ms != null && <span className="ft-tag">{formatDuration(page.load_ms)}</span>}
        {failed > 0 && <span className="ft-badge ft-badge--bad">{t('report.failedCount', { n: failed })}</span>}
      </button>
      {open && (
        <div className="ft-pagecard-body">
          <ul className="ft-checks">
            {page.checks.map((c) => (
              <li key={c.name} className={`ft-check ft-check--${c.status}`}>
                <CheckPill status={c.status} />
                <code>{label('check', c.name)}</code>
                {c.message && <span className="ft-muted ft-small" dir="ltr">{c.message}</span>}
              </li>
            ))}
          </ul>
          {page.screenshot_artifact_id && !expired && (
            <AuthBlobImage
              load={() => loadArtifact(page.screenshot_artifact_id as string)}
              alt={`${page.url} (${page.viewport})`}
              onExpired={onArtifactsExpired}
              onOpen={onOpenImage}
            />
          )}
        </div>
      )}
    </div>
  );
};

export const SmokeReport: React.FC<ReportProps> = (props) => {
  const { t, label } = useFtT();
  const { run } = props;
  const viewports = Array.from(new Set(run.pages.map((p) => p.viewport)));
  const [filter, setFilter] = useState<string>('all');
  const pages = filter === 'all' ? run.pages : run.pages.filter((p) => p.viewport === filter);
  if (run.pages.length === 0) return null;
  return (
    <section className="ft-card">
      <div className="ft-row">
        <h2 className="ft-card-title ft-grow">{t('report.pages')}</h2>
        {viewports.length > 1 && (
          <div className="ft-segment" role="tablist">
            {['all', ...viewports].map((v) => (
              <button key={v} type="button" role="tab" aria-selected={filter === v} className={filter === v ? 'is-active' : ''} onClick={() => setFilter(v)}>
                {v === 'all' ? t('report.all') : label('viewport', v)}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="ft-stack">
        {pages.map((p, i) => <PageCard key={`${p.url}-${p.viewport}-${i}`} page={p} {...props} />)}
      </div>
    </section>
  );
};

// ── scenario ────────────────────────────────────────────────────────────────
export const ScenarioResults: React.FC<ReportProps> = ({ run, loadArtifact, onOpenImage, onArtifactsExpired, expired }) => {
  const { t, label } = useFtT();
  const firstFailed = run.steps.find((s) => s.status === 'failed');
  const failedRef = useRef<HTMLLIElement | null>(null);
  useEffect(() => {
    failedRef.current?.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }, [firstFailed?.index]);
  if (run.steps.length === 0) return null;
  return (
    <section className="ft-card">
      <h2 className="ft-card-title">{t('report.steps')}</h2>
      <p className="ft-muted ft-small">{t('report.skippedAfterFailure')}</p>
      <ol className="ft-steps">
        {run.steps.map((s) => (
          <li
            key={`${s.viewport ?? ''}-${s.index}`}
            ref={s === firstFailed ? failedRef : undefined}
            className={`ft-step ft-step--${s.status} ${s === firstFailed ? 'is-first-failed' : ''}`}
          >
            <div className="ft-row">
              <span className="ft-step-num">{s.index + 1}</span>
              <code className="ft-grow">{label('action', s.action)}</code>
              {s.viewport && <span className="ft-tag">{label('viewport', s.viewport)}</span>}
              <span className="ft-muted ft-small">{formatDuration(s.duration_ms)}</span>
              <CheckPill status={s.status} />
            </div>
            {s.message && <div className="ft-step-msg" dir="ltr">{s.message}</div>}
            {s.screenshot_artifact_id && !expired && (
              <AuthBlobImage
                load={() => loadArtifact(s.screenshot_artifact_id as string)}
                alt={t('report.failureShot')}
                onExpired={onArtifactsExpired}
                onOpen={onOpenImage}
              />
            )}
          </li>
        ))}
      </ol>
    </section>
  );
};

// ── observe ─────────────────────────────────────────────────────────────────
/** "fill label Email = test@example.test" : one readable line per suggested step. */
export const describeStep = (s: ScenarioStep): string => {
  const parts: string[] = [String(s.action)];
  if (s.url) parts.push(s.url);
  if (s.target) parts.push(s.target.type, s.target.name ? `${s.target.value} (${s.target.name})` : s.target.value);
  if (s.value !== undefined) parts.push(`= ${s.value}`);
  if (s.contains) parts.push(s.contains);
  if (s.text) parts.push(s.text);
  if (s.key) parts.push(s.key);
  if (s.name) parts.push(s.name);
  return parts.join(' ');
};

export const ObserveResult: React.FC<{ run: RunDetail; onLoadSteps: () => void }> = ({ run, onLoadSteps }) => {
  const { t, label } = useFtT();
  return (
    <>
      <section className="ft-card">
        <div className="ft-row">
          <h2 className="ft-card-title ft-grow">{t('observe.forms')}</h2>
          {run.ai_values && (
            <span className="ft-tag ft-tag--accent"><Sparkles size={12} /> {t('observe.ai')}: {label('ai', run.ai_values.status)}{run.ai_values.calls != null ? ` (${t('observe.calls', { n: run.ai_values.calls })})` : ''}</span>
          )}
        </div>
        {run.forms.length === 0 && <p className="ft-muted">{t('observe.noForms')}</p>}
        {run.forms.map((f) => (
          <div key={f.form_id} className="ft-form-found">
            <div className="ft-small"><strong>{f.form_id}</strong> <code dir="ltr">{f.action || '/'}</code> {f.same_origin ? t('observe.sameOrigin') : t('observe.crossOrigin')}</div>
            <div className="ft-tablewrap">
              <table className="ft-table">
                <thead><tr><th>{t('observe.field')}</th><th>{t('observe.type')}</th><th>{t('observe.required')}</th><th>{t('observe.status')}</th></tr></thead>
                <tbody>
                  {f.fields.map((fl) => (
                    <tr key={fl.field_id}>
                      <td>{fl.label}</td>
                      <td><code>{fl.type}</code></td>
                      <td>{fl.required ? t('common.yes') : t('common.no')}</td>
                      <td>{fl.skipped ? <span className="ft-badge ft-badge--muted">{t('observe.skipped')}{fl.skip_reason ? `: ${label('skip', fl.skip_reason)}` : ''}</span> : t('observe.willFill')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </section>

      {run.suggested_steps.length > 0 && (
        <section className="ft-card">
          <h2 className="ft-card-title">{t('observe.suggested')}</h2>
          <ol className="ft-steps">
            {run.suggested_steps.map((s, i) => (
              <li key={i} className="ft-step"><span className="ft-step-num">{i + 1}</span> <code dir="ltr">{describeStep(s)}</code></li>
            ))}
          </ol>
          <p className="ft-muted ft-small">{t('observe.loadHint')}</p>
          <div className="ft-actions">
            <button type="button" className="ft-btn ft-btn--primary" onClick={onLoadSteps}>{t('observe.load')}</button>
          </div>
        </section>
      )}
    </>
  );
};