/**
 * FrontendNewRunPage.tsx   route:  /dashboard/frontend-tests/new   (optional ?project=<project_id>)
 * New test run: smoke / scenario (+ AI step suggestions inside scenario; the back end has no observe mode).
 *
 * Calls (hand-off pages 4, 8, 10, 12):
 *   new project  -> UPM create project, keep its id, then POST .../projects/{project_id}/frontend-runs
 *   existing     -> POST .../projects/{project_id}/frontend-runs   (no UPM call)
 * project_name never goes into the run body. If the run POST fails (400 / 429 / 503) the form keeps the
 * project_id it already has, so a retry never creates a second project.
 * Secrets live only in this component's state: they are sent once in the POST body and never stored.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { AlertTriangle, Loader2, Sparkles } from 'lucide-react';
import FtLayout from './FtLayout';
import { ProblemBanner, useCountdown } from './FtCommon';
import ScenarioBuilder, { type SecretDraft } from './ScenarioBuilder';
import { useFtT } from '../../locales/frontendTestsTranslations';
import frontendTestsApi from '../../services/frontendTestsApi.service';
import {
  FT_ROUTES, MAX_STEPS, SECRET_NAME_RE, draftToStep, newDraft, normalizeName, stepToDraft, suggestProjectName,
  validateDraft, validateTargetUrl, type StepDraft,
} from '../../services/frontendTestsUtils';
import {
  FtProblem, RUN_MODES, VIEWPORTS,
  type CreateRunBody, type RunMode, type ScenarioStep, type UpmProject, type Viewport,
} from '../../types/frontendTests';

/** server `details` keys that have a place under a control; anything else is listed under the banner */
const INLINE_KEYS = ['target_url', 'crawl_depth', 'viewports', 'ownership_confirmed', 'allow_submit', 'steps', 'secrets', 'ai_values'];

const defaultViewports = (mode: RunMode): Viewport[] => (mode === 'smoke' ? ['desktop', 'mobile'] : ['desktop']);

const FrontendNewRunPage: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const { t, label } = useFtT();
  const prefill = (location.state ?? {}) as { mode?: RunMode; steps?: ScenarioStep[]; targetUrl?: string };

  // ── form state ────────────────────────────────────────────────────────────
  const [mode, setMode] = useState<RunMode>(prefill.mode && RUN_MODES.includes(prefill.mode) ? prefill.mode : 'smoke');
  const [targetUrl, setTargetUrl] = useState(prefill.targetUrl ?? '');
  const [projectName, setProjectName] = useState('');
  const [nameEdited, setNameEdited] = useState(false);
  const [existingId, setExistingId] = useState(searchParams.get('project') ?? '');
  const [projects, setProjects] = useState<UpmProject[]>([]);
  const [crawlDepth, setCrawlDepth] = useState<0 | 1>(1);
  const [viewports, setViewports] = useState<Viewport[]>(defaultViewports(prefill.mode ?? 'smoke'));
  const [ownership, setOwnership] = useState(false);
  const [allowSubmit, setAllowSubmit] = useState(false);
  const [steps, setSteps] = useState<StepDraft[]>(() => (prefill.steps && prefill.steps.length > 0 ? prefill.steps.map(stepToDraft) : [newDraft('goto')]));
  const [secrets, setSecrets] = useState<SecretDraft[]>([]);
  const [goal, setGoal] = useState('');
  const [suggesting, setSuggesting] = useState(false);
  const [suggestProblem, setSuggestProblem] = useState<FtProblem | null>(null);
  const [suggestWarnings, setSuggestWarnings] = useState<string[]>([]);
  const [suggestedCount, setSuggestedCount] = useState<number | null>(null);

  const [showErrors, setShowErrors] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [problem, setProblem] = useState<FtProblem | null>(null);
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const { left, start: startCountdown } = useCountdown();

  // ── existing projects (picker) ────────────────────────────────────────────
  useEffect(() => {
    let cancelled = false;
    frontendTestsApi.listUpmProjects().then((list) => { if (!cancelled) setProjects(list); }).catch(() => { /* picker stays empty: "No projects yet" */ });
    return () => { cancelled = true; };
  }, []);

  // viewport default follows the mode until the user touches the checkboxes
  const viewportsTouched = useRef(false);
  useEffect(() => {
    if (!viewportsTouched.current) setViewports(defaultViewports(mode));
  }, [mode]);

  // project name suggestion follows the URL until the user edits it by hand
  useEffect(() => {
    if (!nameEdited && !existingId) setProjectName(suggestProjectName(targetUrl));
  }, [targetUrl, nameEdited, existingId]);

  const duplicate = useMemo(
    () => (!existingId && projectName.trim() ? projects.find((p) => normalizeName(p.title) === normalizeName(projectName)) : undefined),
    [existingId, projectName, projects],
  );

  // ── client validation (mirror of the server) ──────────────────────────────
  const secretNames = secrets.map((s) => s.name.trim()).filter(Boolean);
  const usedSecrets = new Set(steps.map((s) => s.secret).filter(Boolean));
  const unusedSecrets = secretNames.filter((n) => !usedSecrets.has(n));

  const urlProblem = validateTargetUrl(targetUrl);
  const stepErrors: Record<string, string> = {};
  if (mode === 'scenario') {
    for (const d of steps) {
      const e = validateDraft(d, targetUrl, secretNames);
      if (e) stepErrors[d.id] = e;
    }
  }
  const secretErrors: Record<string, string> = {};
  if (mode === 'scenario') {
    secrets.forEach((s) => {
      const n = s.name.trim();
      if (!SECRET_NAME_RE.test(n)) secretErrors[s.id] = 'val.secret.name';
      else if (secretNames.filter((x) => x === n).length > 1) secretErrors[s.id] = 'val.secret.duplicate';
      else if (s.value === '') secretErrors[s.id] = 'val.secret.value';
    });
  }
  const nameError = existingId ? null : !projectName.trim() ? 'val.name.required' : projectName.trim().length > 255 ? 'val.name.long' : duplicate ? 'val.name.duplicate' : null;
  const stepsCountError = mode === 'scenario' && (steps.length < 1 || steps.length > MAX_STEPS) ? 'val.steps.count' : null;
  const viewportsError = mode === 'scenario' && viewports.length === 0 ? 'val.viewports' : null;
  const hasClientErrors =
    !!urlProblem || !!nameError || !!viewportsError || !!stepsCountError ||
    Object.keys(stepErrors).length > 0 || Object.keys(secretErrors).length > 0 || (mode === 'scenario' && unusedSecrets.length > 0);

  // ── submit ────────────────────────────────────────────────────────────────
  const buildBody = (): CreateRunBody => {
    const base = { target_url: targetUrl.trim(), mode, ownership_confirmed: true } as const;
    if (mode === 'smoke') return { ...base, crawl_depth: crawlDepth, viewports: ['desktop'] };
    return {
      ...base,
      viewports,
      allow_submit: allowSubmit,
      ...(secrets.length > 0 ? { secrets: secrets.map((s) => ({ name: s.name.trim(), type: 'password' as const, value: s.value })) } : {}),
      steps: steps.map(draftToStep),
    };
  };

  /** Uses the chosen project, or creates it once (a retry or a suggestion never creates a second project). */
  const ensureProject = async (): Promise<{ id: string; name: string }> => {
    if (existingId) return { id: existingId, name: projects.find((p) => p.id === existingId)?.title ?? '' };
    const created = await frontendTestsApi.createUpmProject(projectName.trim());
    setProjects((prev) => [...prev, created]);
    setExistingId(created.id);
    return { id: created.id, name: created.title };
  };

  const suggest = async () => {
    setSuggestProblem(null);
    setSuggestWarnings([]);
    setSuggestedCount(null);
    setShowErrors(true);
    if (urlProblem || nameError || !goal.trim() || !ownership) return;
    setSuggesting(true);
    try {
      const project = await ensureProject();
      const validSecretNames = secretNames.filter((n) => SECRET_NAME_RE.test(n));
      const result = await frontendTestsApi.suggestSteps(project.id, { target_url: targetUrl.trim(), goal: goal.trim(), secret_names: validSecretNames, context: 'none' });
      const drafts = result.suggested_steps.slice(0, MAX_STEPS).map(stepToDraft);
      if (drafts.length > 0) {
        const untouched = steps.length === 1 && steps[0].action === 'goto' && steps[0].url.trim() === '';
        setSteps(untouched ? drafts : [...steps, ...drafts].slice(0, MAX_STEPS));
      }
      setSuggestedCount(drafts.length);
      setSuggestWarnings(result.warnings);
    } catch (e) {
      setSuggestProblem(e as FtProblem);
    } finally {
      setSuggesting(false);
    }
  };

  const submit = useCallback(async () => {
    setShowErrors(true);
    setProblem(null);
    setServerErrors({});
    if (hasClientErrors || !ownership) return;

    setSubmitting(true);
    try {
      // from now on this form uses the project it just created, so a retry never creates a second one
      const { id: projectId, name } = await ensureProject();
      const result = await frontendTestsApi.createRun(projectId, buildBody());
      setSecrets([]);
      navigate(FT_ROUTES.run(projectId, result.run_id), { state: { initial: result.report, projectName: name || undefined } });
    } catch (e) {
      const p = e as FtProblem;
      if (p.code === 'rate_limited') {
        const seconds = p.retryAfter ?? Number(p.details.retry_after_seconds) ?? 60;
        startCountdown(Number.isFinite(seconds) && seconds > 0 ? seconds : 60);
      } else if (p.code === 'validation_error' || p.code === 'target_not_allowed') {
        const next: Record<string, string> = {};
        if (p.code === 'target_not_allowed') next.target_url = t('err.target_not_allowed');
        for (const [key, value] of Object.entries(p.details)) {
          next[key] = Array.isArray(value) ? value.map(String).join(' ') : String(value);
        }
        setServerErrors(next);
        const onlyInline = Object.keys(next).length > 0 && Object.keys(next).every((k) => INLINE_KEYS.includes(k));
        if (!onlyInline) setProblem(p);
        return;
      }
      setProblem(p);
    } finally {
      setSubmitting(false);
    }
    // buildBody reads the current state on purpose
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasClientErrors, ownership, existingId, projects, projectName, targetUrl, mode, crawlDepth, viewports, allowSubmit, steps, secrets]);

  const toggleViewport = (v: Viewport) => {
    viewportsTouched.current = true;
    setViewports((cur) => (cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v]));
  };

  const fieldError = (clientKey: string | null, serverKey: string): string | null => {
    if (showErrors && clientKey) return t(clientKey);
    return serverErrors[serverKey] ?? null;
  };
  const leftover = Object.entries(serverErrors).filter(([k]) => !INLINE_KEYS.includes(k));

  const startDisabled = !ownership || submitting || left > 0;
  const cancelTo = existingId ? FT_ROUTES.runs(existingId) : FT_ROUTES.projects;
  const urlError = fieldError(urlProblem ? `val.url.${urlProblem}` : null, 'target_url');

  return (
    <FtLayout
      title={t('new.title')}
      crumbs={[{ label: t('layout.brand'), to: FT_ROUTES.projects }, { label: t('new.crumb') }]}
    >
      <ProblemBanner problem={problem} onRetry={problem && problem.status === 503 ? () => void submit() : undefined} onDismiss={() => setProblem(null)} />
      {leftover.length > 0 && (
        <ul className="ft-field-error">{leftover.map(([k, v]) => <li key={k}><code>{k}</code>: {v}</li>)}</ul>
      )}

      <section className="ft-card">
        <div className="ft-label">{t('new.mode')}</div>
        <div className="ft-segment" role="tablist">
          {RUN_MODES.map((m) => (
            <button key={m} type="button" role="tab" aria-selected={mode === m} className={mode === m ? 'is-active' : ''} disabled={submitting} onClick={() => setMode(m)}>
              {label('mode', m)}
            </button>
          ))}
        </div>
        <p className="ft-muted ft-small">{t(`new.modeHint.${mode}`)}</p>
      </section>

      <section className="ft-card ft-form">
        <label className="ft-field">
          <span className="ft-label">{t('new.targetUrl')} *</span>
          <input
            className={`ft-input ${urlError ? 'is-invalid' : ''}`}
            dir="ltr"
            type="url"
            inputMode="url"
            placeholder="https://example.com"
            value={targetUrl}
            disabled={submitting}
            onChange={(e) => setTargetUrl(e.target.value)}
          />
          <span className="ft-hint">{t('new.targetUrlHint')}</span>
          {urlError && <span className="ft-field-error">{urlError}</span>}
        </label>

        <label className="ft-field">
          <span className="ft-label">{t('new.projectName')}</span>
          <input
            className={`ft-input ${showErrors && nameError ? 'is-invalid' : ''}`}
            value={existingId ? '' : projectName}
            disabled={submitting || !!existingId}
            placeholder={existingId ? t('new.nameDisabled') : ''}
            onChange={(e) => { setNameEdited(true); setProjectName(e.target.value); }}
          />
          {!existingId && !nameEdited && projectName && <span className="ft-tag ft-tag--accent">{t('new.autoSuggested')}</span>}
          <span className="ft-hint">{t('new.projectNameHint')}</span>
          {showErrors && nameError && <span className="ft-field-error">{t(nameError)}</span>}
          {duplicate && (
            <span className="ft-field-warn">
              {t('val.name.duplicate')}{' '}
              <button type="button" className="ft-link" onClick={() => { setExistingId(duplicate.id); setProjectName(''); }}>{t('new.useExisting')}</button>
            </span>
          )}
        </label>

        <label className="ft-field">
          <span className="ft-label">{t('new.existingProject')}</span>
          <select
            className="ft-input"
            value={existingId}
            disabled={submitting}
            onChange={(e) => { setExistingId(e.target.value); if (!e.target.value) setNameEdited(false); }}
          >
            <option value="">{projects.length === 0 ? t('new.noProjects') : t('new.createNew')}</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
            {existingId && !projects.some((p) => p.id === existingId) && <option value={existingId}>{existingId}</option>}
          </select>
          <span className="ft-hint">{t('new.existingHint')}</span>
        </label>

        {mode === 'smoke' && (
          <label className="ft-field">
            <span className="ft-label">{t('new.crawlDepth')}</span>
            <select className="ft-input" value={crawlDepth} disabled={submitting} onChange={(e) => setCrawlDepth(Number(e.target.value) === 0 ? 0 : 1)}>
              <option value={0}>{t('new.crawl0')}</option>
              <option value={1}>{t('new.crawl1')}</option>
            </select>
            {fieldError(null, 'crawl_depth') && <span className="ft-field-error">{fieldError(null, 'crawl_depth')}</span>}
          </label>
        )}

        {mode === 'scenario' && (
          <div className="ft-field">
            <span className="ft-label">{t('new.viewports')}</span>
            <div className="ft-levels">
              {VIEWPORTS.map((v) => (
                <label key={v} className={`ft-level ${viewports.includes(v) ? 'is-on' : ''}`}>
                  <input type="checkbox" checked={viewports.includes(v)} disabled={submitting} onChange={() => toggleViewport(v)} />
                  {label('viewport', v)}
                </label>
              ))}
            </div>
            {fieldError(viewportsError, 'viewports') && <span className="ft-field-error">{fieldError(viewportsError, 'viewports')}</span>}
          </div>
        )}

        {mode === 'scenario' && (
          <div className="ft-field">
            <label className="ft-check-inline">
              <input type="checkbox" checked={allowSubmit} disabled={submitting} onChange={(e) => setAllowSubmit(e.target.checked)} />
              <strong>{t('new.allowSubmit')}</strong>
            </label>
            <span className="ft-field-warn"><AlertTriangle size={14} /> {t('new.allowSubmitWarn')}</span>
            {serverErrors.allow_submit && <span className="ft-field-error">{serverErrors.allow_submit}</span>}
          </div>
        )}

      </section>

      {mode === 'scenario' && (
        <>
          <section className="ft-card ft-form">
            <div className="ft-label"><Sparkles size={14} /> {t('ai.title')}</div>
            <p className="ft-muted ft-small">{t('ai.hint')}</p>
            <ProblemBanner problem={suggestProblem} onDismiss={() => setSuggestProblem(null)} />
            <textarea
              className={`ft-input ${showErrors && !goal.trim() && suggestedCount === null ? 'is-invalid' : ''}`}
              rows={2}
              maxLength={2000}
              value={goal}
              disabled={suggesting || submitting}
              placeholder={t('ai.goalPlaceholder')}
              onChange={(e) => setGoal(e.target.value)}
            />
            <div className="ft-actions">
              <button type="button" className="ft-btn ft-btn--ghost" disabled={suggesting || submitting || !ownership} onClick={() => void suggest()}>
                {suggesting ? <Loader2 size={14} className="ft-spin" /> : <Sparkles size={14} />} {t('ai.button')}
              </button>
              {!ownership && <span className="ft-hint">{t('ai.needOwnership')}</span>}
            </div>
            {suggestedCount !== null && <div className="ft-hint">{suggestedCount > 0 ? t('ai.added', { n: suggestedCount }) : t('ai.empty')}</div>}
            {suggestWarnings.length > 0 && <ul className="ft-field-warn">{suggestWarnings.map((w, i) => <li key={i}>{w}</li>)}</ul>}
          </section>
          <ScenarioBuilder
            steps={steps}
            onStepsChange={setSteps}
            secrets={secrets}
            onSecretsChange={setSecrets}
            stepErrors={stepErrors}
            secretErrors={secretErrors}
            unusedSecrets={unusedSecrets}
            showErrors={showErrors}
            disabled={submitting}
          />
          {showErrors && stepsCountError && <div className="ft-field-error">{t(stepsCountError)}</div>}
          {showErrors && unusedSecrets.length > 0 && <div className="ft-field-error">{t('val.secret.unused', { names: unusedSecrets.join(', ') })}</div>}
          {(serverErrors.steps || serverErrors.secrets) && <div className="ft-field-error">{[serverErrors.steps, serverErrors.secrets].filter(Boolean).join(' ')}</div>}
        </>
      )}

      <section className="ft-card">
        <label className="ft-check-inline">
          <input type="checkbox" checked={ownership} disabled={submitting} onChange={(e) => setOwnership(e.target.checked)} />
          <strong>{t('new.ownership')} *</strong>
        </label>
        {serverErrors.ownership_confirmed && <div className="ft-field-error">{serverErrors.ownership_confirmed}</div>}
        {showErrors && hasClientErrors && <div className="ft-field-error">{t('val.fixErrors')}</div>}
        {left > 0 && <div className="ft-field-warn">{t('new.rateLimited', { n: left })}</div>}

        <div className="ft-actions">
          <button type="button" className="ft-btn ft-btn--primary" disabled={startDisabled} onClick={() => void submit()}>
            {submitting && <Loader2 size={14} className="ft-spin" />}
            {t('new.start')}{left > 0 ? ` (${left}s)` : ''}
          </button>
          <button type="button" className="ft-btn ft-btn--ghost" disabled={submitting} onClick={() => navigate(cancelTo)}>{t('common.cancel')}</button>
        </div>
      </section>
    </FtLayout>
  );
};

export default FrontendNewRunPage;