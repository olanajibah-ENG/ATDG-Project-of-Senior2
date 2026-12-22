/**
 * components/Tests/JobProgressCard.tsx
 * Status, stage, progress bar, status counters, error box and the job actions
 * (cancel / download / copy link / refresh). Purely presentational: the page owns the handlers.
 */
import React, { useState } from 'react';
import { Ban, Check, Copy, Download, Loader2, RefreshCw } from 'lucide-react';
import { useTestsT } from '../../locales/testsTranslations';
import { TESTS_CAN_CANCEL } from '../../services/testsApi.service';
import { isTerminalJob, type JobDetail, type JobError, type RecordStatus } from '../../types/tests';
import { StatusBadge } from './badges';
import { QuotaUsageDetails, QuotaUsagePanel } from '../QuotaUsage';

interface Props {
  job: JobDetail;
  canGenerate: boolean;
  /** Used for the copy-link button when the job payload has no project_id. */
  projectId?: string;
  cancelling: boolean;
  downloading: boolean;
  onCancel: () => void;
  onDownload: () => void;
  onRefresh: () => void;
}

const COUNTER_ORDER: RecordStatus[] = [
  'ready', 'generated', 'test_failed', 'generation_failed', 'environment_error', 'skipped', 'cancelled', 'pending',
];

/** `error` may be a string or { code, message } (shape not final): handle both. */
const describeError = (e: JobError): { code?: string; message?: string } | null => {
  if (!e) return null;
  if (typeof e === 'string') return { message: e };
  return { code: e.code, message: e.message };
};

const JobProgressCard: React.FC<Props> = ({ job, canGenerate, projectId, cancelling, downloading, onCancel, onDownload, onRefresh }) => {
  const { t, label } = useTestsT();
  const [copied, setCopied] = useState(false);

  const terminal = isTerminalJob(job.status);
  const { total, done, by_status: by } = job.progress;
  const percent = job.percent ?? (total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0);
  const readyCount = by.ready ?? 0;
  const err = describeError(job.error);
  const summaryKey = `job.summary.${job.status}` as Parameters<typeof t>[0];
  const summary = t(summaryKey);

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(`${window.location.origin}/dashboard?testproject=${encodeURIComponent(projectId || job.project_id)}&testjob=${encodeURIComponent(job.job_id)}`);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard may be blocked: ignore */
    }
  };

  return (
    <section className="tp-card">
      <div className="tp-jobhead">
        <div>
          <div className="tp-muted tp-small">{t('job.label')}</div>
          <div className="tp-jobid">
            <code>{job.job_id}</code>
            <button type="button" className="tp-icon-btn" onClick={copyLink} title={t('job.copyLink')}>
              {copied ? <Check size={15} /> : <Copy size={15} />}
            </button>
            {copied && <span className="tp-small tp-muted">{t('job.copied')}</span>}
          </div>
        </div>
        <div className="tp-jobmeta">
          {job.version_number > 0 && <span className="tp-tag">{t('job.version', { v: job.version_number })}</span>}
          <StatusBadge status={job.status} />
        </div>
      </div>

      {/* stage + progress */}
      <div className="tp-stagerow">
        <span className="tp-muted">{t('job.stage')}:</span>
        <strong>{job.stage ? label('stage', job.stage) : '—'}</strong>
        {!terminal && <Loader2 size={14} className="tp-spin" />}
      </div>

      <div className={`tp-bar ${!terminal && total === 0 && job.percent === undefined ? 'is-indeterminate' : ''}`} role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
        <div className="tp-bar-fill" style={{ width: total > 0 || job.percent !== undefined ? `${percent}%` : undefined }} />
      </div>
      <div className="tp-muted tp-small">
        {total > 0 ? t('job.progress', { done, total }) : t('job.preparing')}
        {(total > 0 || job.percent !== undefined) && <strong> · {percent}%</strong>}
        {job.llm_calls !== undefined && (
          <span> · {t('job.llm', { n: job.llm_calls })}{job.tokens?.output !== undefined ? ` · ${t('job.tokensOut', { n: job.tokens.output })}` : ''}</span>
        )}
      </div>

      {/* counters */}
      {total > 0 && (
        <div className="tp-counters">
          {COUNTER_ORDER.filter((s) => (by[s] ?? 0) > 0 || s === 'ready').map((s) => (
            <div key={s} className={`tp-counter tp-counter--${s}`}>
              <div className="tp-counter-num">{by[s] ?? 0}</div>
              <div className="tp-counter-label">{label('status', s)}</div>
            </div>
          ))}
        </div>
      )}

      {job.notices && job.notices.length > 0 && (
        <div className="tp-note">
          {job.notices.map((n) => <div key={n}>{label('notice', n)}</div>)}
        </div>
      )}

      {!terminal && job.cancel_requested_at && (
        <div className="tp-note">{t('job.cancelRequested', { time: new Date(job.cancel_requested_at).toLocaleString() })}</div>
      )}

      {/* result summary / error */}
      {terminal && summary !== summaryKey && (
        <div className={`tp-note tp-note--${job.status}`}>{summary}</div>
      )}
      {/* stopped by the daily AI limit: the back end sends the numbers it saw in error.quota; if it did not, read the current ones */}
      {terminal && (job.status === 'blocked_quota' || err?.code === 'quota_exceeded') && (
        (typeof job.error === 'object' && job.error?.quota)
          ? <QuotaUsageDetails snapshot={job.error.quota} exceeded compact />
          : <QuotaUsagePanel exceeded compact />
      )}
      {err && (
        <div className="tp-alert tp-alert--error">
          <div className="tp-alert-body">
            <div>{err.message ?? (err.code ? label('err', err.code) : t('err.unknown'))}</div>
            {err.code && <div className="tp-alert-meta"><code>{err.code}</code></div>}
          </div>
        </div>
      )}

      {/* actions */}
      <div className="tp-actions">
        <button
          type="button"
          className="tp-btn tp-btn--primary"
          disabled={!terminal || readyCount === 0 || downloading}
          onClick={onDownload}
          title={!terminal || readyCount === 0 ? t('job.downloadHint') : undefined}
        >
          {downloading ? <Loader2 size={16} className="tp-spin" /> : <Download size={16} />}
          {downloading ? t('job.downloading') : t('job.download')}
        </button>

        {canGenerate && TESTS_CAN_CANCEL && !terminal && (
          <button type="button" className="tp-btn tp-btn--danger" disabled={cancelling || !!job.cancel_requested_at} onClick={onCancel}>
            {cancelling || job.cancel_requested_at ? <Loader2 size={16} className="tp-spin" /> : <Ban size={16} />}
            {cancelling || job.cancel_requested_at ? t('job.cancelling') : t('job.cancel')}
          </button>
        )}

        <button type="button" className="tp-btn tp-btn--ghost" onClick={onRefresh}>
          <RefreshCw size={16} />
          {t('job.refresh')}
        </button>
      </div>
    </section>
  );
};

export default JobProgressCard;