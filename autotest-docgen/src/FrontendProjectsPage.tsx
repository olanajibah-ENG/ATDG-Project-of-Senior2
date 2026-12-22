/**
 * FrontendProjectsPage.tsx   route:  /dashboard/frontend-tests
 * Frontend Tested Projects: only projects that have at least one frontend run (grouped list).
 * GET /api/analysis/tests/projects/frontend-runs?group=by_project&limit=20&cursor=
 */
import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FlaskConical, Plus } from 'lucide-react';
import FtLayout from './components/FrontendTests/FtLayout';
import { EmptyState, Loading, ProblemBanner, StatusBadge } from './components/FrontendTests/FtCommon';
import { useFtT } from './locales/frontendTestsTranslations';
import frontendTestsApi from './services/frontendTestsApi.service';
import { FT_ROUTES, formatDateTime } from './services/frontendTestsUtils';
import { FtProblem, type ProjectGroup } from './types/frontendTests';

const FrontendProjectsPage: React.FC = () => {
  const navigate = useNavigate();
  const { t, language } = useFtT();
  const [items, setItems] = useState<ProjectGroup[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [problem, setProblem] = useState<FtProblem | null>(null);

  const load = useCallback(async (next: string | null) => {
    next ? setLoadingMore(true) : setLoaded(false);
    setProblem(null);
    try {
      const page = await frontendTestsApi.listProjects({ cursor: next });
      setItems((prev) => (next ? [...prev, ...page.items] : page.items));
      setCursor(page.next_cursor);
    } catch (e) {
      setProblem(e as FtProblem);
    } finally {
      setLoaded(true);
      setLoadingMore(false);
    }
  }, []);

  useEffect(() => { void load(null); }, [load]);

  const newRun = () => navigate(FT_ROUTES.newRun);

  return (
    <FtLayout
      title={t('projects.title')}
      subtitle={t('projects.subtitle')}
      crumbs={[{ label: t('layout.brand') }]}
      actions={<button type="button" className="ft-btn ft-btn--primary" onClick={newRun}><Plus size={16} /> {t('projects.newRun')}</button>}
    >
      <ProblemBanner problem={problem} onRetry={() => load(null)} />

      {!loaded ? (
        <Loading />
      ) : items.length === 0 && !problem ? (
        <section className="ft-card">
          <EmptyState
            icon={<FlaskConical size={28} />}
            title={t('projects.empty.title')}
            text={t('projects.empty.text')}
            action={<button type="button" className="ft-btn ft-btn--primary" onClick={newRun}>{t('projects.empty.cta')}</button>}
          />
        </section>
      ) : (
        items.length > 0 && (
          <section className="ft-card">
            <div className="ft-tablewrap">
              <table className="ft-table">
                <thead>
                  <tr>
                    <th>{t('projects.col.project')}</th>
                    <th>{t('projects.col.runs')}</th>
                    <th>{t('projects.col.status')}</th>
                    <th>{t('projects.col.target')}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {items.map((p) => (
                    <tr key={p.project_id}>
                      <td>
                        <strong>{p.project_name}</strong>
                        <div className="ft-muted ft-small">project_id {p.project_id}</div>
                      </td>
                      <td>{p.run_count}</td>
                      <td><StatusBadge status={p.latest_status} /></td>
                      <td className="ft-mono ft-ellipsis" dir="ltr" title={p.last_run_at ? formatDateTime(p.last_run_at, language) : undefined}>{p.last_target_url}</td>
                      <td>
                        <button
                          type="button"
                          className="ft-btn ft-btn--ghost ft-btn--sm"
                          onClick={() => navigate(FT_ROUTES.runs(p.project_id), { state: { projectName: p.project_name } })}
                        >
                          {t('common.viewDetails')}
                        </button>
                      </td>
                    </tr>
                  ))}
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
          </section>
        )
      )}
    </FtLayout>
  );
};

export default FrontendProjectsPage;