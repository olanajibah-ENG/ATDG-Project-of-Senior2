/**
 * components/Tests/ReviewerCoverageModal.tsx
 * "Test Coverage History" for the reviewer: a list of projects, each with a [Coverage] button; the button opens the
 * same coverage screens the developer sees (read-only), for THAT project only. [<-] goes back to the list.
 *
 * The backend has no "list all projects" route for reviewers yet (ReviewerProjectsView is not registered), so the
 * list is built from the project_id of the generated files the reviewer can already read. A project without any
 * generated file is therefore not listed, and rows show the short id instead of the name.
 */
import React, { useEffect, useMemo, useState } from 'react';
import { LineChart, Loader2 } from 'lucide-react';
import apiClient from '../../services/apiClient';
import { toProblem } from '../../services/testsApi.service';
import { useTestsT } from '../../locales/testsTranslations';
import type { ApiProblem } from '../../types/tests';
import ModalShell from './ModalShell';
import ErrorBanner from './ErrorBanner';
import CoverageHistoryView from './CoverageHistoryView';
import { formatWhen } from './format';

interface Row {
  id: string;
  files: number;
  last: string | null;
}

interface Props {
  projectId?: string | null;
  onClose: () => void;
}

const ReviewerCoverageModal: React.FC<Props> = ({ projectId, onClose }) => {
  const { t, language } = useTestsT();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState<ApiProblem | null>(null);
  const [reload, setReload] = useState(0);
  const [selected, setSelected] = useState<string | null>(projectId ?? null);

  useEffect(() => {
    let cancelled = false;
    setRows(null);
    setError(null);
    apiClient
      .get('/api/analysis/generated-files/')
      .then((res) => {
        if (cancelled) return;
        const d = res.data;
        const raw: Array<{ project_id?: string | null; created_at?: string }> = Array.isArray(d)
          ? d
          : d?.files || d?.results || d?.data || [];
        const byProject = new Map<string, Row>();
        raw.forEach((f) => {
          if (!f.project_id) return;
          const id = String(f.project_id);
          const row = byProject.get(id) ?? { id, files: 0, last: null };
          row.files += 1;
          if (f.created_at && (!row.last || Date.parse(f.created_at) > Date.parse(row.last))) row.last = f.created_at;
          byProject.set(id, row);
        });
        setRows([...byProject.values()].sort((a, b) => (Date.parse(b.last ?? '') || 0) - (Date.parse(a.last ?? '') || 0)));
      })
      .catch((e) => {
        if (!cancelled) setError(toProblem(e));
      });
    return () => {
      cancelled = true;
    };
  }, [reload]);

  const shortId = (id: string) => id.slice(-10);
  const loading = rows === null && !error;
  const list = useMemo(() => rows ?? [], [rows]);

  if (selected) {
    return (
      <ModalShell
        title={t('cov.title')}
        subtitle={t('cov.projectId', { id: shortId(selected) })}
        size="lg"
        onClose={onClose}
        onBack={() => setSelected(null)}
      >
        <CoverageHistoryView key={selected} project={{ id: selected, title: shortId(selected) }} />
      </ModalShell>
    );
  }

  return (
    <ModalShell title={t('rcov.title')} subtitle={t('rcov.subtitle')} size="md" onClose={onClose}>
      {loading && (
        <div className="tp-muted tp-row"><Loader2 size={16} className="tp-spin" /> {t('common.loading')}</div>
      )}
      <ErrorBanner problem={error} onRetry={error ? () => setReload((n) => n + 1) : undefined} />
      {rows && list.length === 0 && <div className="tp-empty">{t('rcov.empty')}</div>}
      {list.length > 0 && (
        <ul className="tp-plist">
          {list.map((p) => (
            <li key={p.id} className="tp-prow">
              <div className="tp-prow-title" title={p.id}>
                {t('cov.projectId', { id: shortId(p.id) })}
                <span className="tp-muted tp-small">
                  {' · '}{t('rcov.files', { n: p.files })}
                  {p.last ? ` · ${t('rcov.last', { when: formatWhen(p.last, language) })}` : ''}
                </span>
              </div>
              <div className="tp-prow-actions">
                <button type="button" className="tp-btn tp-btn--ghost tp-btn--sm" onClick={() => setSelected(p.id)}>
                  <LineChart size={14} />{t('cov.open')}
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </ModalShell>
  );
};

export default ReviewerCoverageModal;
