/**
 * services/frontendTestsUtils.ts
 * Pure helpers for Feature 6: URL checks, project-name suggestion, step drafts
 * (what the scenario builder edits) and small formatters. No React, no HTTP.
 */
import {
  ACTIONS, TARGET_TYPES, WAIT_STATES,
  type ActionName, type RunSummary, type ScenarioStep, type StepTarget, type TargetType, type WaitState,
} from '../types/frontendTests';

// ── target URL ──────────────────────────────────────────────────────────────
export type UrlProblem = 'required' | 'too_long' | 'invalid' | 'scheme' | 'credentials' | 'port' | 'private';

const isIPv4 = (h: string) => /^\d{1,3}(\.\d{1,3}){3}$/.test(h);

export const isPrivateHost = (hostname: string): boolean => {
  const h = hostname.toLowerCase();
  if (h === 'localhost' || h.endsWith('.localhost') || h.endsWith('.local') || h.endsWith('.internal')) return true;
  if (h.startsWith('[')) {
    const v6 = h.slice(1, -1);
    return v6 === '::1' || v6 === '::' || v6.startsWith('fc') || v6.startsWith('fd') || v6.startsWith('fe80');
  }
  if (isIPv4(h)) {
    const [a, b] = h.split('.').map(Number);
    return a === 10 || a === 127 || a === 0 || (a === 169 && b === 254) || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
  }
  // a name without a dot ("intranet") is not a public address
  return !h.includes('.');
};

/** Client-side mirror of the server rule: public http(s) address, port 80 or 443 only. The server has the last word. */
export const validateTargetUrl = (raw: string): UrlProblem | null => {
  const value = raw.trim();
  if (!value) return 'required';
  if (value.length > 2048) return 'too_long';
  let u: URL;
  try {
    u = new URL(value);
  } catch {
    return 'invalid';
  }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') return 'scheme';
  if (u.username || u.password) return 'credentials';
  if (u.port !== '' && u.port !== '80' && u.port !== '443') return 'port';
  if (isPrivateHost(u.hostname)) return 'private';
  return null;
};

/** "https://www.Example.com:443/shop" -> "example.com". Empty when the URL is not usable yet. */
export const suggestProjectName = (raw: string): string => {
  const value = raw.trim();
  if (!value) return '';
  try {
    const u = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(value) ? value : `https://${value}`);
    const host = u.hostname.toLowerCase().replace(/^www\./, '');
    return host.includes('.') || host.startsWith('[') ? host : '';
  } catch {
    return '';
  }
};

/** Same name = same text after trimming, collapsing spaces and ignoring case. */
export const normalizeName = (s: string): string => s.normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase();

// ── scenario step drafts ────────────────────────────────────────────────────
export interface StepDraft {
  id: string;
  action: ActionName;
  url: string;
  targetType: TargetType;
  targetValue: string;
  targetName: string;
  value: string;
  /** name of a secret used as the value; '' = plain text */
  secret: string;
  checked: boolean;
  key: string;
  state: WaitState;
  timeoutMs: string;
  text: string;
  contains: string;
  name: string;
}

let draftCounter = 0;
export const newDraft = (action: ActionName = 'goto'): StepDraft => ({
  id: `s${Date.now().toString(36)}${(draftCounter++).toString(36)}`,
  action, url: '', targetType: 'label', targetValue: '', targetName: '', value: '', secret: '',
  checked: true, key: '', state: 'visible', timeoutMs: '', text: '', contains: '', name: '',
});

/** Which controls a step action needs (mirrors the "Fields per Action" table of the hand-off). */
export const ACTION_FIELDS: Record<ActionName, { url?: boolean; target?: 'required' | 'optional'; value?: boolean; secretPicker?: boolean; checked?: boolean; key?: boolean; state?: boolean; timeout?: boolean; text?: boolean; contains?: boolean; name?: boolean }> = {
  goto: { url: true },
  click: { target: 'required' },
  fill: { target: 'required', value: true, secretPicker: true },
  select: { target: 'required', value: true },
  check: { target: 'required', checked: true },
  press: { target: 'optional', key: true },
  wait_for: { target: 'required', state: true, timeout: true },
  expect_visible: { target: 'required' },
  expect_text: { target: 'optional', text: true },
  expect_url: { contains: true },
  screenshot: { name: true },
};

export const secretPlaceholder = (name: string): string => '${secret:' + name + '}';
const SECRET_RE = /^\$\{secret:([A-Z][A-Z0-9_]{0,63})\}$/;
export const secretNameOf = (value: unknown): string | null => {
  const m = typeof value === 'string' ? SECRET_RE.exec(value) : null;
  return m ? m[1] : null;
};

/** Draft -> the JSON the back end expects (only the fields of that action). */
export const draftToStep = (d: StepDraft): ScenarioStep => {
  const f = ACTION_FIELDS[d.action];
  const step: ScenarioStep = { action: d.action };
  if (f.url) step.url = d.url.trim();
  if (f.target && (f.target === 'required' || d.targetValue.trim() !== '')) {
    const target: StepTarget = { type: d.targetType, value: d.targetValue.trim() };
    if (d.targetType === 'role' && d.targetName.trim()) target.name = d.targetName.trim();
    step.target = target;
  }
  if (f.value) step.value = d.secret ? secretPlaceholder(d.secret) : d.value;
  if (f.checked) step.checked = d.checked;
  if (f.key) step.key = d.key.trim();
  if (f.state) step.state = d.state;
  if (f.timeout && d.timeoutMs.trim() !== '') step.timeout_ms = Number(d.timeoutMs);
  if (f.text) step.text = d.text;
  if (f.contains) step.contains = d.contains.trim();
  if (f.name) step.name = d.name.trim();
  return step;
};

/** A step coming from the back end (observe suggestions) -> an editable draft. Unknown actions fall back to goto. */
export const stepToDraft = (s: ScenarioStep): StepDraft => {
  const action = (ACTIONS as readonly string[]).includes(String(s.action)) ? (s.action as ActionName) : 'goto';
  const d = newDraft(action);
  d.url = s.url ?? '';
  if (s.target) {
    d.targetType = (TARGET_TYPES as readonly string[]).includes(s.target.type) ? s.target.type : 'label';
    d.targetValue = s.target.value ?? '';
    d.targetName = s.target.name ?? '';
  }
  const secret = secretNameOf(s.value);
  if (secret) d.secret = secret;
  else d.value = typeof s.value === 'string' ? s.value : '';
  if (typeof s.checked === 'boolean') d.checked = s.checked;
  d.key = s.key ?? '';
  if (s.state && (WAIT_STATES as readonly string[]).includes(s.state)) d.state = s.state as WaitState;
  d.timeoutMs = typeof s.timeout_ms === 'number' ? String(s.timeout_ms) : '';
  d.text = s.text ?? '';
  d.contains = s.contains ?? '';
  d.name = s.name ?? '';
  return d;
};

export const SCREENSHOT_NAME_RE = /^[A-Za-z0-9_-]+$/;
/** Same rule as the back end: UPPER_CASE, starts with a letter, at most 64 characters. */
export const SECRET_NAME_RE = /^[A-Z][A-Z0-9_]{0,63}$/;
export const MAX_STEPS = 30;

/** Translation key of the first problem of a step, or null when it is valid (mirror of the server validator). */
export const validateDraft = (d: StepDraft, targetUrl: string, secretNames: string[]): string | null => {
  const f = ACTION_FIELDS[d.action];
  if (f.url) {
    const url = d.url.trim();
    if (!url) return 'step.err.url_required';
    if (!url.startsWith('/') || url.startsWith('//')) {
      try {
        if (new URL(url).origin !== new URL(targetUrl).origin) return 'step.err.url_origin';
      } catch {
        return 'step.err.url_origin';
      }
    }
  }
  if (f.target === 'required' && !d.targetValue.trim()) return 'step.err.target_required';
  if (f.value && !d.secret && d.value === '' && d.action === 'fill') return 'step.err.value_required';
  if (f.value && d.action === 'select' && d.value === '') return 'step.err.value_required';
  if (d.secret && !secretNames.includes(d.secret)) return 'step.err.secret_unknown';
  if (f.key && !d.key.trim()) return 'step.err.key_required';
  if (f.contains && !d.contains.trim()) return 'step.err.contains_required';
  if (f.text && !d.text.trim()) return 'step.err.text_required';
  if (f.timeout && d.timeoutMs.trim() !== '' && !(Number(d.timeoutMs) > 0)) return 'step.err.timeout_invalid';
  if (f.name && !SCREENSHOT_NAME_RE.test(d.name.trim())) return 'step.err.screenshot_name';
  return null;
};

/** Soft warning: a plain-text value typed into something that looks like a password field. */
export const looksLikePasswordFill = (d: StepDraft): boolean =>
  d.action === 'fill' && !d.secret && d.value !== '' && /pass(word)?|pwd|كلمة\s*(ال)?(سر|مرور)/i.test(d.targetValue);

// ── back-end step format (F6 spec 07) <-> the editor format ─────────────────
const TARGET_KEY: Record<string, string> = { role: 'role', label: 'label', text: 'text', 'test-id': 'test_id', css: 'css' };

/** Editor step -> the exact JSON the back end validates (target as {label:..}, select.option, expect_text.contains boolean ...). */
export const toBackendStep = (s: ScenarioStep): Record<string, unknown> => {
  const out: Record<string, unknown> = { action: s.action };
  if (s.target && s.target.value) {
    const target: Record<string, string> = { [TARGET_KEY[s.target.type] ?? s.target.type]: s.target.value };
    if (s.target.type === 'role' && s.target.name) target.name = s.target.name;
    out.target = target;
  }
  switch (s.action) {
    case 'goto': out.url = s.url ?? ''; break;
    case 'fill': out.value = s.value ?? ''; break;
    case 'select': out.option = s.value ?? ''; break;
    case 'check': out.checked = s.checked !== false; break;
    case 'press': out.key = s.key ?? ''; break;
    case 'wait_for':
      out.state = s.state ?? 'visible';
      if (typeof s.timeout_ms === 'number') out.timeout_ms = s.timeout_ms;
      break;
    case 'expect_text': out.text = s.text ?? ''; out.contains = true; break;
    case 'expect_url': out.contains = s.contains ?? ''; break;
    case 'screenshot': out.name = s.name ?? ''; break;
    default: break;
  }
  return out;
};

/** A step as the back end returns / suggests it -> the editor format. Unknown shapes are kept as far as possible. */
export const fromBackendStep = (raw: unknown): ScenarioStep => {
  const r = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
  const step: ScenarioStep = { action: typeof r.action === 'string' ? r.action : 'goto' };
  const t = r.target;
  if (t && typeof t === 'object') {
    const o = t as Record<string, unknown>;
    const pairs: Array<[string, TargetType]> = [['role', 'role'], ['label', 'label'], ['text', 'text'], ['test_id', 'test-id'], ['css', 'css']];
    for (const [key, type] of pairs) {
      if (typeof o[key] === 'string') {
        const target: StepTarget = { type, value: o[key] as string };
        if (type === 'role' && typeof o.name === 'string') target.name = o.name;
        step.target = target;
        break;
      }
    }
  }
  if (typeof r.url === 'string') step.url = r.url;
  if (typeof r.value === 'string') step.value = r.value;
  if (typeof r.option === 'string') step.value = r.option;
  if (typeof r.checked === 'boolean') step.checked = r.checked;
  if (typeof r.key === 'string') step.key = r.key;
  if (typeof r.state === 'string') step.state = r.state;
  if (typeof r.timeout_ms === 'number') step.timeout_ms = r.timeout_ms;
  if (typeof r.text === 'string') step.text = r.text;
  if (typeof r.contains === 'string') step.contains = r.contains;
  if (typeof r.equals === 'string') step.contains = r.equals;
  if (typeof r.name === 'string' && step.action === 'screenshot') step.name = r.name;
  return step;
};

// ── formatters ──────────────────────────────────────────────────────────────
export const formatDuration = (ms: number | null | undefined): string => {
  if (ms == null) return '-';
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`;
};

export const formatBytes = (n: number | null | undefined): string => {
  if (!n || n < 0) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
};

export const formatDateTime = (iso: string | null | undefined, lang: string, withSeconds = false): string => {
  if (!iso) return '-';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(lang === 'ar' ? 'ar' : 'en-GB', {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', ...(withSeconds ? { second: '2-digit' } : {}),
  });
};

/** { passed: 39, checks_total: 42 } -> "39/42" (null when the summary has nothing to show). */
export const ratio = (done?: number, total?: number): string | null =>
  typeof done === 'number' && typeof total === 'number' ? `${done}/${total}` : null;

/** Value of the summary used in the runs list: [translation key, params] or null. */
export const summaryPhrase = (mode: string, status: string, s: RunSummary | null): { key: string; params?: Record<string, string | number> } | null => {
  if (!s) return status === 'queued' || status === 'running' ? { key: mode === 'observe' ? 'runs.inspecting' : 'runs.running' } : null;
  if (mode === 'smoke') {
    const r = ratio(s.passed, s.checks_total);
    return r ? { key: 'runs.checksPassed', params: { r } } : null;
  }
  if (mode === 'scenario') {
    const r = ratio(s.passed, s.steps_total);
    return r ? { key: 'runs.stepsPassed', params: { r } } : null;
  }
  return typeof s.forms === 'number' ? { key: 'runs.forms', params: { n: s.forms } } : null;
};

// ── routes of the Feature 6 screens (registered in App.tsx) ─────────────────
export const FT_ROUTES = {
  projects: '/dashboard/frontend-tests',
  newRun: '/dashboard/frontend-tests/new',
  runs: (projectId: string) => `/dashboard/frontend-tests/projects/${encodeURIComponent(projectId)}`,
  run: (projectId: string, runId: string) => `/dashboard/frontend-tests/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}`,
};