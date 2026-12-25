/**
 * components/Tests/RecordsTable.tsx  (export: RecordsTab)
 * GET /jobs/{id}/records/  with the server-side filters ?status ?level ?path.
 * One row per (unit x level). Shows the generated test file path for ready tests.
 *
 * Opening a row loads GET /jobs/{id}/records/{record_id}/ (code, run output, attempts, and for
 * suspected_code_bug the model's explanation).
 */
import React, { useEffect, useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { Loader2 } from 'lucide-react';
import { testsApi } from '../../services/testsApi.service';
import { useJobResource } from '../../hooks/useTestJob';
import { useTestsT } from '../../locales/testsTranslations';
import { ALL_LEVELS, type JobFile, type RecordStatus, type TestLevel } from '../../types/tests';
import { LevelPill } from './badges';
import ErrorBanner from './ErrorBanner';
import SubsetRunsPanel from './SubsetRuns';

/** Details of ONE test: statement of what was verified, the code, and the sandbox run output. */
const RecordDetailBox: React.FC<{ jobId: string; recordId: string }> = ({ jobId, recordId }) => {
  const { t } = useTestsT();
  const { data, loading, error } = useJobResource(() => testsApi.getRecord(jobId, recordId), `${jobId}|${recordId}`);
  if (loading && !data) return <div className="tp-muted tp-row"><Loader2 size={16} className="tp-spin" /> {t('common.loading')}</div>;
  if (error || !data) return <div className="tp-muted tp-small">{t('record.none')}</div>;
  return (
    <div className="tp-recdetail">
      {data.notice && <div className="tp-note">{data.notice}</div>}
      {data.reason_detail && <div className="tp-small tp-muted">{data.reason_detail}</div>}
      {data.group_id && (
        <div className="tp-small">
          <div><span className="tp-muted">{t('record.group')}: </span><code>{data.group_id}</code></div>
          {data.entry_unit_id && <div><span className="tp-muted">{t('record.entry')}: </span><code dir="ltr">{data.entry_unit_id}</code></div>}
          {data.member_unit_ids && data.member_unit_ids.length > 0 && (
            <div><span className="tp-muted">{t('record.members')}: </span>{data.member_unit_ids.map((m) => <code key={m} dir="ltr" style={{ marginInlineEnd: 6 }}>{m}</code>)}</div>
          )}
          <div>
            <span className="tp-muted">{t('record.covered')}: </span>
            {data.covered_unit_ids && data.covered_unit_ids.length > 0
              ? data.covered_unit_ids.map((m) => <code key={m} dir="ltr" style={{ marginInlineEnd: 6 }}>{m}</code>)
              : <span className="tp-dash">—</span>}
          </div>
        </div>
      )}
      <div className="tp-small tp-muted">
        {data.attempts_used !== undefined && <span>{t('record.attempts', { n: data.attempts_used })} · </span>}
        {data.executed !== undefined && <span>{data.executed ? t('record.executed') : t('record.notExecuted')}</span>}
        {data.run?.duration_s != null && <span> · {data.run.duration_s}s</span>}
      </div>
      {data.explanation && typeof data.explanation === 'object' && (
        <div className="tp-note">
          <strong>{t('record.explanation')}</strong>
          {data.explanation.explanation && <div>{data.explanation.explanation}</div>}
          {data.explanation.location && <div className="tp-small"><span className="tp-muted">{t('record.exp.location')}: </span><code dir="ltr">{data.explanation.location}</code></div>}
          {data.explanation.quote && <pre className="tp-code" dir="ltr">{data.explanation.quote}</pre>}
          {data.explanation.observed && <div className="tp-small"><span className="tp-muted">{t('record.exp.observed')}: </span><code dir="ltr">{data.explanation.observed}</code></div>}
          {data.explanation.expected && <div className="tp-small"><span className="tp-muted">{t('record.exp.expected')}: </span><code dir="ltr">{data.explanation.expected}</code></div>}
        </div>
      )}
      {typeof data.explanation === 'string' && data.explanation && <div className="tp-note">{data.explanation}</div>}
      {data.attempts.length > 1 && (
        <div className="tp-small tp-muted">
          <strong>{t('record.attemptsList')}</strong>
          <ul style={{ margin: '4px 0 0', paddingInlineStart: 18 }}>
            {data.attempts.map((a, i) => (
              <li key={a.n ?? i}>
                #{a.n ?? i + 1} {a.purpose ?? ''}{a.outcome ? ` — ${a.outcome}` : ''}{a.cause ? ` (${a.cause})` : ''}
                {a.changed_assertions && a.changed_assertions.length > 0 ? ` · ${t('record.attempt.changed', { n: a.changed_assertions.length })}` : ''}
              </li>
            ))}
          </ul>
        </div>
      )}
      {data.test_code && <pre className="tp-code" dir="ltr">{data.test_code}</pre>}
      {data.run?.output && <pre className="tp-code tp-code--out" dir="ltr">{data.run.output}</pre>}
    </div>
  );
};

const STATUSES: RecordStatus[] = ['ready', 'test_failed', 'generation_failed', 'environment_error', 'skipped', 'cancelled', 'generated', 'planned', 'pending'];
const PAGE_SIZE = 25;

interface Props {
  jobId: string;
  files: JobFile[];
  /** changes whenever the job progressed, so the table reloads while the job runs */
  refreshKey: string;
  /** only completed / completed_with_issues jobs accept "re-run selected tests" */
  jobStatus: string;
}

const RecordsTab: React.FC<Props> = ({ jobId, files, refreshKey, jobStatus }) => {
  const { t, label } = useTestsT();
  const [status, setStatus] = useState<RecordStatus | ''>('');
  const [level, setLevel] = useState<TestLevel | ''>('');
  const [path, setPath] = useState('');
  const [page, setPage] = useState(0);
  const [openId, setOpenId] = useState<string | null>(null);
  // S6: ready records ticked for "re-run selected"; kept while filtering and paging
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const canSelect = jobStatus === 'completed' || jobStatus === 'completed_with_issues';
  const toggle = (id: string) => setSelected((cur) => { const next = new Set(cur); if (next.has(id)) next.delete(id); else next.add(id); return next; });

  const { data, loading, error } = useJobResource(
    () => testsApi.getRecords(jobId, { status, level, path }),
    `${jobId}|${status}|${level}|${path}|${refreshKey}`,
  );

  // filters changed -> go back to the first page
  useEffect(() => setPage(0), [status, level, path]);

  const items = data?.items ?? [];
  const pages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
  const slice = items.slice(page * PAGE_SIZE, page * PAGE_SIZE + PAGE_SIZE);

  return (
    <div>
      <div className="tp-filters">
        <label>
          <span>{t('records.status')}</span>
          <select className="tp-input" value={status} onChange={(e) => setStatus(e.target.value as RecordStatus | '')}>
            <option value="">{t('records.all')}</option>
            {STATUSES.map((s) => <option key={s} value={s}>{label('status', s)}</option>)}
          </select>
        </label>
        <label>
          <span>{t('records.level')}</span>
          <select className="tp-input" value={level} onChange={(e) => setLevel(e.target.value as TestLevel | '')}>
            <option value="">{t('records.all')}</option>
            {ALL_LEVELS.map((l) => <option key={l} value={l}>{t(`level.${l}` as 'level.unit')}</option>)}
          </select>
        </label>
        <label className="tp-grow">
          <span>{t('records.file')}</span>
          <select className="tp-input" value={path} onChange={(e) => setPath(e.target.value)}>
            <option value="">{t('records.all')}</option>
            {files.map((f) => <option key={f.path} value={f.path}>{f.path}</option>)}
          </select>
        </label>
        {loading && <Loader2 size={16} className="tp-spin tp-filter-spin" />}
      </div>

      <ErrorBanner problem={error} />

      <SubsetRunsPanel jobId={jobId} jobStatus={jobStatus} selected={Array.from(selected)} onStarted={() => setSelected(new Set())} />

      {!error && items.length === 0 && !loading && <div className="tp-empty">{t('records.empty')}</div>}

      {items.length > 0 && (
        <>
          <div className="tp-tablewrap">
            <table className="tp-table">
              <thead>
                <tr>
                  {canSelect && <th className="tp-check-col" title={t('subset.select')} />}
                  <th>{t('records.unit')}</th>
                  <th>{t('records.level')}</th>
                  <th>{t('records.status')}</th>
                  <th>{t('records.testFile')}</th>
                </tr>
              </thead>
              <tbody>
                {slice.map((r) => (
                  <React.Fragment key={r.id}>
                  <tr className="tp-row-click" onClick={() => setOpenId(openId === r.id ? null : r.id)}>
                    {canSelect && (
                      <td className="tp-check-col" onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          aria-label={t('subset.select')}
                          disabled={r.status !== 'ready'}
                          checked={selected.has(r.id)}
                          onChange={() => toggle(r.id)}
                        />
                      </td>
                    )}
                    <td>
                      <span className="tp-rowtoggle">{openId === r.id ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</span>
                      <div className="tp-mono" title={r.unit_id}>{r.unit_id}</div>
                      {r.file && <div className="tp-muted tp-small tp-filepath" title={r.file}>{r.file}</div>}
                    </td>
                    <td>{r.level ? t(`level.${r.level}` as 'level.unit') : <span className="tp-dash">—</span>}</td>
                    <td>
                      <LevelPill status={r.status} />
                      {r.reason_code && <div className="tp-muted tp-small tp-reason">{label('reason', r.reason_code)}</div>}
                    </td>
                    <td>{r.test_path ? <span className="tp-mono tp-filepath" title={r.test_path}>{r.test_path}</span> : <span className="tp-dash">—</span>}</td>
                  </tr>
                  {openId === r.id && (
                    <tr><td colSpan={canSelect ? 5 : 4}><RecordDetailBox jobId={jobId} recordId={r.id} /></td></tr>
                  )}
                  </React.Fragment>
                ))}
              </tbody>
            </table>
          </div>

          <div className="tp-pager">
            <span className="tp-muted tp-small">{t('records.showing', { n: slice.length, total: items.length })}</span>
            <div>
              <button type="button" className="tp-btn tp-btn--ghost tp-btn--sm" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>
                {t('records.prev')}
              </button>
              <span className="tp-small tp-pagenum">{page + 1} / {pages}</span>
              <button type="button" className="tp-btn tp-btn--ghost tp-btn--sm" disabled={page + 1 >= pages} onClick={() => setPage((p) => p + 1)}>
                {t('records.next')}
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
};

export default RecordsTab;