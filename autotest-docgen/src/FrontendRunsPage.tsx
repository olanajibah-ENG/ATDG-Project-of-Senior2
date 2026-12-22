/**
 * FrontendRunsPage.tsx   route:  /dashboard/frontend-tests/projects/:project_id
 * Runs of one project (newest first), status filter and "Load more" (opaque cursor).
 * GET /api/analysis/tests/projects/{project_id}/frontend-runs?status=&limit=20&cursor=
 */
import React, { useCallback, useEffect, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { FlaskConical, Plus } from 'lucide-react';
import FtLayout from './components/FrontendTests/FtLayout';
import { EmptyState, FullPageState, Loading, ProblemBanner, StatusBadge } from './components/FrontendTests/FtCommon';
import { useFtT } from './locales/frontendTestsTranslations';
import frontendTestsApi from './services/frontendTestsApi.service';
import { FT_ROUTES, formatDateTime, summaryPhrase } from './services/frontendTestsUtils';
import { FtProblem, RUN_STATUSES, type RunListItem } from './types/frontendTests';

const FrontendRunsPage: React.FC = () => {
  const { project_id = '' } = useParams<{ project_id: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const { t, label, language } = useFtT();

  const [projectName, setProjectName] = useState<string | null>((location.state as { projectName?: string } | null)?.projectName ?? null);
  const [status, setStatus] = useState('');
  const [items, setItems] = useState<RunListItem[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [problem, setProblem] = useState<FtProblem | null>(null);

  useEffect(() => {
    if (projectName) return;
    let cancelled = false;
    void frontendTestsApi.getProjectName(project_id).then((n) => { if (!cancelled) setProjectName(n); });
    return () => { cancelled = true; };
  }, [project_id, projectName]);

  const load = useCallback(async (next: string | null) => {
    next ? setLoadingMore(true) : setLoaded(false);
    setProblem(null);
    try {
      const page = await frontendTestsApi.listRuns(project_id, { status: status || undefined, cursor: next });
      setItems((prev) => (next ? [...prev, ...page.items] : page.items));
      setCursor(page.next_cursor);
    } catch (e) {
      setProblem(e as FtProblem);
    } finally {
      setLoaded(true);
      setLoadingMore(false);
    }
  }, [project_id, status]);

  useEffect(() => { void load(null); }, [load]);

  const name = projectName ?? project_id;
  const newRunUrl = `${FT_ROUTES.newRun}?project=${encodeURIComponent(project_id)}`;
  const crumbs = [{ label: t('layout.brand'), to: FT_ROUTES.projects }, { label: name }];
  const backTo = FT_ROUTES.projects;

  if (problem && (problem.status === 403 || problem.status === 404)) {
    return (
      <FtLayout title={name} crumbs={crumbs}>
        <section className="ft-card"><FullPageState kind={problem.status === 403 ? 'forbidden' : 'not_found'} backTo={backTo} backLabel={t('common.backToProjects')} /></section>
      </FtLayout>
    );
  }

  return (
    <FtLayout
      title={t('runs.title', { name })}
      subtitle={`project_id ${project_id}`}
      crumbs={crumbs}
      actions={<button type="button" className="ft-btn ft-btn--primary" onClick={() => navigate(newRunUrl)}><Plus size={16} /> {t('runs.newRun')}</button>}
    >
      <ProblemBanner problem={problem} onRetry={() => load(null)} />

      <section className="ft-card">
        <div className="ft-filters">
          <label>
            {t('runs.filter')}
            <select className="ft-input ft-input--auto" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">{t('report.all')}</option>
              {RUN_STATUSES.map((s) => <option key={s} value={s}>{label('status', s)}</option>)}
            </select>
          </label>
        </div>

        {!loaded ? (
          <Loading />
        ) : items.length === 0 && !problem ? (
          <EmptyState
            icon={<FlaskConical size={28} />}
            title={status ? t('runs.emptyFiltered') : t('runs.empty.title', { name })}
            text={status ? undefined : t('runs.empty.text')}
            action={status ? undefined : <button type="button" className="ft-btn ft-btn--primary" onClick={() => navigate(newRunUrl)}>{t('runs.newRun')}</button>}
          />
        ) : (
          items.length > 0 && (
            <>
              <div className="ft-tablewrap">
                <table className="ft-table">
                  <thead>
                    <tr><th>{t('runs.col.target')}</th><th>{t('runs.col.mode')}</th><th>{t('runs.col.status')}</th><th>{t('runs.col.created')}</th><th /></tr>
                  </thead>
                  <tbody>
                    {items.map((r) => {
                      const phrase = summaryPhrase(r.mode, r.status, r.summary);
                      return (
                        <tr key={r.run_id}>
                          <td>
                            <div className="ft-mono ft-ellipsis" dir="ltr">{r.target_url}</div>
                            {phrase && <div className="ft-muted ft-small">{t(phrase.key, phrase.params)}</div>}
                          </td>
                          <td><span className="ft-tag">{label('mode', r.mode)}</span></td>
                          <td><StatusBadge status={r.status} /></td>
                          <td>{formatDateTime(r.created_at, language)}</td>
                          <td>
                            <button type="button" className="ft-btn ft-btn--ghost ft-btn--sm" onClick={() => navigate(FT_ROUTES.run(project_id, r.run_id), { state: { projectName: name } })}>
                              {t('common.viewDetails')}
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {cursor && (
                <div className="ft-pager">
                  <button type="button" className="ft-btn ft-btn--ghost" disabled={loadingMore} onClick={() => load(cursor)}>
                    {loadingMore ? t('common.loading') : t('common.loadMore')}
                  </button>
                </div>
              )}
            </>
          )
        )}
      </section>
    </FtLayout>
  );
};

export default FrontendRunsPage;