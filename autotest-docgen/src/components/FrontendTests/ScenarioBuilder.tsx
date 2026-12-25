/**
 * components/FrontendTests/ScenarioBuilder.tsx
 * Step list + masked secrets for a "scenario" run (hand-off pages 10, 15, 16).
 * The parent owns the state (steps, secrets) and the validation; this only renders and edits it.
 * Secrets: typed once into a password input, never shown again, never stored anywhere but this state.
 */
import React from 'react';
import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-react';
import { useFtT } from '../../locales/frontendTestsTranslations';
import {
  ACTION_FIELDS, MAX_STEPS, looksLikePasswordFill, newDraft, secretPlaceholder, type StepDraft,
} from '../../services/frontendTestsUtils';
import { ACTIONS, TARGET_TYPES, WAIT_STATES, type ActionName, type TargetType, type WaitState } from '../../types/frontendTests';

export interface SecretDraft {
  id: string;
  name: string;
  value: string;
}

let secretCounter = 0;
export const newSecret = (): SecretDraft => ({ id: `k${Date.now().toString(36)}${(secretCounter++).toString(36)}`, name: '', value: '' });

interface Props {
  steps: StepDraft[];
  onStepsChange: (steps: StepDraft[]) => void;
  secrets: SecretDraft[];
  onSecretsChange: (secrets: SecretDraft[]) => void;
  /** step id -> translation key of its problem (only shown when showErrors) */
  stepErrors: Record<string, string>;
  secretErrors: Record<string, string>;
  /** names of secrets that no step uses */
  unusedSecrets: string[];
  showErrors: boolean;
  disabled?: boolean;
}

const ScenarioBuilder: React.FC<Props> = ({ steps, onStepsChange, secrets, onSecretsChange, stepErrors, secretErrors, unusedSecrets, showErrors, disabled }) => {
  const { t, label } = useFtT();
  const secretNames = secrets.map((s) => s.name.trim()).filter(Boolean);

  const patchStep = (id: string, patch: Partial<StepDraft>) =>
    onStepsChange(steps.map((s) => (s.id === id ? { ...s, ...patch } : s)));
  const move = (i: number, dir: -1 | 1) => {
    const j = i + dir;
    if (j < 0 || j >= steps.length) return;
    const next = [...steps];
    [next[i], next[j]] = [next[j], next[i]];
    onStepsChange(next);
  };
  const patchSecret = (id: string, patch: Partial<SecretDraft>) =>
    onSecretsChange(secrets.map((s) => (s.id === id ? { ...s, ...patch } : s)));

  return (
    <>
      {/* ── secrets ─────────────────────────────────────────────── */}
      <section className="ft-card">
        <div className="ft-row">
          <h2 className="ft-card-title ft-grow">{t('builder.secrets')}</h2>
          <button type="button" className="ft-btn ft-btn--ghost ft-btn--sm" disabled={disabled} onClick={() => onSecretsChange([...secrets, newSecret()])}>
            <Plus size={14} /> {t('builder.addSecret')}
          </button>
        </div>
        <p className="ft-muted ft-small">{t('builder.secretsHint')}</p>
        {secrets.map((s) => (
          <div key={s.id} className="ft-secret">
            <div className="ft-secret-row">
              <input
                className="ft-input ft-mono"
                dir="ltr"
                placeholder="TEST_PASS"
                aria-label={t('builder.secretName')}
                value={s.name}
                disabled={disabled}
                autoComplete="off"
                onChange={(e) => patchSecret(s.id, { name: e.target.value })}
              />
              <span className="ft-tag">password</span>
              <input
                className="ft-input"
                type="password"
                dir="ltr"
                autoComplete="new-password"
                placeholder="••••••••••"
                aria-label={t('builder.secretValue')}
                value={s.value}
                disabled={disabled}
                onChange={(e) => patchSecret(s.id, { value: e.target.value })}
              />
              <button type="button" className="ft-icon-btn" disabled={disabled} aria-label={t('common.remove')} onClick={() => onSecretsChange(secrets.filter((x) => x.id !== s.id))}>
                <Trash2 size={16} />
              </button>
            </div>
            {showErrors && secretErrors[s.id] && <div className="ft-field-error">{t(secretErrors[s.id])}</div>}
            {s.name.trim() && unusedSecrets.includes(s.name.trim()) && <div className="ft-field-warn">{t('builder.secretUnused', { name: s.name.trim() })}</div>}
          </div>
        ))}
      </section>

      {/* ── steps ───────────────────────────────────────────────── */}
      <section className="ft-card">
        <div className="ft-row">
          <h2 className="ft-card-title ft-grow">{t('builder.steps')} ({steps.length} / {MAX_STEPS})</h2>
          <button
            type="button"
            className="ft-btn ft-btn--ghost ft-btn--sm"
            disabled={disabled || steps.length >= MAX_STEPS}
            onClick={() => onStepsChange([...steps, newDraft(steps.length === 0 ? 'goto' : 'click')])}
          >
            <Plus size={14} /> {t('builder.addStep')}
          </button>
        </div>
        {steps.length === 0 && <p className="ft-muted">{t('builder.noSteps')}</p>}

        <ol className="ft-builder-steps">
          {steps.map((d, i) => {
            const f = ACTION_FIELDS[d.action];
            return (
              <li key={d.id} className="ft-bstep">
                <div className="ft-bstep-head">
                  <span className="ft-step-num">{i + 1}</span>
                  <select className="ft-input ft-input--auto" aria-label={t('builder.action')} value={d.action} disabled={disabled} onChange={(e) => patchStep(d.id, { action: e.target.value as ActionName })}>
                    {ACTIONS.map((a) => <option key={a} value={a}>{label('action', a)}</option>)}
                  </select>
                  <div className="ft-grow" />
                  <button type="button" className="ft-icon-btn" disabled={disabled || i === 0} aria-label={t('builder.moveUp')} onClick={() => move(i, -1)}><ArrowUp size={16} /></button>
                  <button type="button" className="ft-icon-btn" disabled={disabled || i === steps.length - 1} aria-label={t('builder.moveDown')} onClick={() => move(i, 1)}><ArrowDown size={16} /></button>
                  <button type="button" className="ft-icon-btn" disabled={disabled} aria-label={t('common.remove')} onClick={() => onStepsChange(steps.filter((s) => s.id !== d.id))}><Trash2 size={16} /></button>
                </div>

                <div className="ft-bstep-fields">
                  {f.url && (
                    <label className="ft-field">
                      <span className="ft-label">{t('builder.url')}</span>
                      <input className="ft-input" dir="ltr" placeholder="/login" value={d.url} disabled={disabled} onChange={(e) => patchStep(d.id, { url: e.target.value })} />
                    </label>
                  )}

                  {f.target && (
                    <>
                      <label className="ft-field ft-field--sm">
                        <span className="ft-label">{t('builder.targetType')}{f.target === 'optional' ? ` (${t('common.optional')})` : ''}</span>
                        <select className="ft-input" value={d.targetType} disabled={disabled} onChange={(e) => patchStep(d.id, { targetType: e.target.value as TargetType })}>
                          {TARGET_TYPES.map((x) => <option key={x} value={x}>{x}</option>)}
                        </select>
                      </label>
                      <label className="ft-field">
                        <span className="ft-label">{t('builder.targetValue')}</span>
                        <input className="ft-input" dir="ltr" value={d.targetValue} disabled={disabled} onChange={(e) => patchStep(d.id, { targetValue: e.target.value })} />
                      </label>
                      {d.targetType === 'role' && (
                        <label className="ft-field">
                          <span className="ft-label">{t('builder.targetName')}</span>
                          <input className="ft-input" dir="ltr" placeholder="Sign in" value={d.targetName} disabled={disabled} onChange={(e) => patchStep(d.id, { targetName: e.target.value })} />
                        </label>
                      )}
                    </>
                  )}

                  {f.value && (
                    <label className="ft-field">
                      <span className="ft-label">{t('builder.value')}</span>
                      {d.secret ? (
                        <code className="ft-chip" dir="ltr">{secretPlaceholder(d.secret)}</code>
                      ) : (
                        <input className="ft-input" dir="ltr" value={d.value} disabled={disabled} onChange={(e) => patchStep(d.id, { value: e.target.value })} />
                      )}
                    </label>
                  )}
                  {f.secretPicker && (
                    <label className="ft-field ft-field--sm">
                      <span className="ft-label">{t('builder.useSecret')}</span>
                      <select className="ft-input" value={d.secret} disabled={disabled} onChange={(e) => patchStep(d.id, { secret: e.target.value })}>
                        <option value="">{t('builder.plainText')}</option>
                        {Array.from(new Set(secretNames)).map((n) => <option key={n} value={n}>{n}</option>)}
                        {d.secret && !secretNames.includes(d.secret) && <option value={d.secret}>{d.secret}</option>}
                      </select>
                    </label>
                  )}

                  {f.checked && (
                    <label className="ft-check-inline">
                      <input type="checkbox" checked={d.checked} disabled={disabled} onChange={(e) => patchStep(d.id, { checked: e.target.checked })} />
                      {t('builder.checked')}
                    </label>
                  )}
                  {f.key && (
                    <label className="ft-field ft-field--sm">
                      <span className="ft-label">{t('builder.key')}</span>
                      <input className="ft-input" dir="ltr" placeholder="Enter" value={d.key} disabled={disabled} onChange={(e) => patchStep(d.id, { key: e.target.value })} />
                    </label>
                  )}
                  {f.state && (
                    <label className="ft-field ft-field--sm">
                      <span className="ft-label">{t('builder.state')}</span>
                      <select className="ft-input" value={d.state} disabled={disabled} onChange={(e) => patchStep(d.id, { state: e.target.value as WaitState })}>
                        {WAIT_STATES.map((x) => <option key={x} value={x}>{x}</option>)}
                      </select>
                    </label>
                  )}
                  {f.timeout && (
                    <label className="ft-field ft-field--sm">
                      <span className="ft-label">{t('builder.timeout')} ({t('common.optional')})</span>
                      <input className="ft-input" type="number" min={1} dir="ltr" value={d.timeoutMs} disabled={disabled} onChange={(e) => patchStep(d.id, { timeoutMs: e.target.value })} />
                    </label>
                  )}
                  {f.text && (
                    <label className="ft-field">
                      <span className="ft-label">{t('builder.text')}</span>
                      <input className="ft-input" value={d.text} disabled={disabled} onChange={(e) => patchStep(d.id, { text: e.target.value })} />
                    </label>
                  )}
                  {f.contains && (
                    <label className="ft-field">
                      <span className="ft-label">{t('builder.contains')}</span>
                      <input className="ft-input" dir="ltr" placeholder="/dashboard" value={d.contains} disabled={disabled} onChange={(e) => patchStep(d.id, { contains: e.target.value })} />
                    </label>
                  )}
                  {f.name && (
                    <label className="ft-field">
                      <span className="ft-label">{t('builder.shotName')}</span>
                      <input className="ft-input" dir="ltr" placeholder="dashboard" value={d.name} disabled={disabled} onChange={(e) => patchStep(d.id, { name: e.target.value })} />
                    </label>
                  )}
                </div>

                {showErrors && stepErrors[d.id] && <div className="ft-field-error">{t(stepErrors[d.id])}</div>}
                {looksLikePasswordFill(d) && <div className="ft-field-warn">{t('builder.passwordWarn')}</div>}
              </li>
            );
          })}
        </ol>
      </section>
    </>
  );
};

export default ScenarioBuilder;