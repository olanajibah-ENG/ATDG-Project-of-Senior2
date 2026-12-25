/**
 * components/Tests/PlanPanel.tsx  (export: PlanTab)
 * GET /jobs/{id}/plan/ : units that will be tested, files that were skipped and why,
 * and the total number of work items (unit x level).
 */
import React from 'react';
import { Loader2 } from 'lucide-react';
import { testsApi } from '../../services/testsApi.service';
import { useJobResource } from '../../hooks/useTestJob';
import { useTestsT } from '../../locales/testsTranslations';

const PlanTab: React.FC<{ jobId: string }> = ({ jobId }) => {
  const { t, label } = useTestsT();
  const { data, loading, error } = useJobResource(() => testsApi.getPlan(jobId), jobId);

  if (loading && !data) return <div className="tp-muted tp-row"><Loader2 size={16} className="tp-spin" /> {t('common.loading')}</div>;
  if (error || !data) return <div className="tp-empty">{t('plan.none')}</div>;

  // The backend plan lists only id/file/kind per unit; show the levels column only when it carries data.
  const hasLevels = data.units.some((u) => u.tiers && u.tiers.length > 0);

  return (
    <div>
      <div className="tp-counters">
        <div className="tp-counter"><div className="tp-counter-num">{data.work_items_count}</div><div className="tp-counter-label">{t('plan.workItems')}</div></div>
        <div className="tp-counter"><div className="tp-counter-num">{data.units.length}</div><div className="tp-counter-label">{t('plan.units')}</div></div>
        <div className="tp-counter tp-counter--skipped"><div className="tp-counter-num">{data.skipped.length}</div><div className="tp-counter-label">{t('plan.skipped')}</div></div>
      </div>

      <div className="tp-tablewrap">
        <table className="tp-table">
          <thead>
            <tr><th>{t('plan.unit')}</th>{hasLevels && <th>{t('plan.levels')}</th>}<th>{t('plan.kind')}</th></tr>
          </thead>
          <tbody>
            {data.units.map((u) => (
              <tr key={u.id}>
                <td>
                  <span className="tp-mono" title={u.qualname ?? u.id}>{u.qualname ?? u.id}</span>
                  {((u.file && !(u.qualname == null && u.id.startsWith(u.file))) || u.lines) && (
                    <div className="tp-muted tp-small tp-plan-file" title={u.file}>
                      {u.file}{u.lines ? ` L${u.lines[0]}–${u.lines[1]}` : ''}
                    </div>
                  )}
                </td>
                {hasLevels && (
                  <td>{u.tiers && u.tiers.length ? u.tiers.map((l) => t(`level.${l}` as 'level.unit')).join(' · ') : <span className="tp-dash">—</span>}</td>
                )}
                <td className="tp-muted tp-small">
                  {u.kind}
                  {u.branches !== undefined && ` · ${t('plan.branches', { n: u.branches })}`}
                  {u.raises && u.raises.length > 0 && <div className="tp-mono">{u.raises.join(', ')}</div>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {data.integration_groups && (
        <>
          <h4 className="tp-subtitle">{t('plan.groups')}</h4>
          <div className="tp-tablewrap">
            <table className="tp-table">
              <thead>
                <tr><th>{t('plan.group')}</th><th>{t('plan.members')}</th><th>{t('plan.mock')}</th></tr>
              </thead>
              <tbody>
                {data.integration_groups.map((g) => (
                  <tr key={g.group_id}>
                    <td>
                      <strong className="tp-group-id" title={g.group_id}>{g.group_id}</strong>
                      <div className="tp-mono tp-small" title={g.entry}>{g.entry}</div>
                    </td>
                    <td className="tp-small">
                      {g.members.join(', ')}
                      {g.depth !== undefined && <div className="tp-muted">{t('plan.depth', { d: g.depth, s: g.size ?? g.members.length })}</div>}
                      {g.note && <div className="tp-muted">{g.note}</div>}
                    </td>
                    <td className="tp-mono tp-small">{g.mock.length ? g.mock.join(', ') : <span className="tp-dash">—</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      <h4 className="tp-subtitle">{t('plan.skipped')}</h4>
      {data.skipped.length === 0 ? (
        <div className="tp-muted tp-small">{t('plan.noSkipped')}</div>
      ) : (
        <div className="tp-tablewrap">
          <table className="tp-table">
            <tbody>
              {data.skipped.map((s) => (
                <tr key={`${s.path}|${s.reason}`}>
                  <td>
                    <span className="tp-filepath" title={s.path}>{s.path}</span>
                    {s.kind && <span className="tp-muted tp-small"> · {s.kind}</span>}
                  </td>
                  <td className="tp-muted">
                    {label('reason', s.reason)}
                    {s.detail && <div className="tp-small">{s.detail}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

export default PlanTab;