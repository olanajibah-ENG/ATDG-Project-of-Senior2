import { useEffect, useRef, useState, type FormEvent } from 'react';
import axios from 'axios';
import { Gauge, Plus, RefreshCw } from 'lucide-react';
import {
  quotaApi, type QuotaAudit, type QuotaLimits, type QuotaNumber, type QuotaPolicy, type QuotaScope,
} from '../services/quotaApi';
import './Quota.css';

const fields = {
  max_requests: 'Requests',
  max_input_tokens: 'Input tokens',
  max_output_tokens: 'Output tokens',
} as const;
const limitKeys = Object.keys(fields) as (keyof QuotaLimits)[];
const formatNumber = new Intl.NumberFormat('en');
const formatLimit = (limit: QuotaNumber | null) =>
  limit === null ? 'Unlimited' : formatNumber.format(typeof limit === 'string' ? BigInt(limit) : limit);
// The back end refuses a max_requests above its QUOTA_MAX_REQUESTS (50 by default) and its message is shown under the
// field. If VITE_QUOTA_MAX_REQUESTS is set (to the same value as the back end), the form also checks it before sending.
const REQUEST_CAP = Number(import.meta.env.VITE_QUOTA_MAX_REQUESTS) || null;

/** Users the admin page already knows, so a policy can show "User · 7 (alice)" and the form can suggest ids. */
export interface QuotaUserHint { id: number | string; username: string; email?: string }
type Names = Record<string, string>;

const scopeLabel = (policy: Pick<QuotaPolicy, 'scope_type' | 'scope_value'>, names: Names = {}) =>
  policy.scope_type === 'global' ? 'Global'
    : policy.scope_type === 'user'
      ? `User · ${policy.scope_value}${names[String(policy.scope_value)] ? ` (${names[String(policy.scope_value)]})` : ''}`
      : `Role · ${policy.scope_value}`;

type Action = { kind: 'create' } | { kind: 'edit' | 'disable'; policy: QuotaPolicy };
type Errors = Record<string, string>;

function policyErrors(error: unknown, fallback: string): Errors {
  const body: unknown = axios.isAxiosError(error) ? error.response?.data : null;
  if (!body || typeof body !== 'object') return { detail: fallback };
  const errors: Errors = {};
  for (const [field, value] of Object.entries(body)) {
    if (typeof value === 'string') errors[field] = value;
    if (Array.isArray(value)) errors[field] = value.filter(item => typeof item === 'string').join(' ');
  }
  return Object.values(errors).some(Boolean) ? errors : { detail: fallback };
}

function PolicyDialog({ action, onClose, onSaved, users, names }: {
  action: Action; onClose: () => void; onSaved: () => void; users: QuotaUserHint[]; names: Names;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const policy = action.kind === 'create' ? null : action.policy;
  const [scope, setScope] = useState<QuotaScope>(policy?.scope_type ?? 'global');
  const [scopeValue, setScopeValue] = useState(policy?.scope_value ?? '');
  const [entries, setEntries] = useState(() => ({
    max_requests: String(policy?.max_requests ?? ''),
    max_input_tokens: String(policy?.max_input_tokens ?? ''),
    max_output_tokens: String(policy?.max_output_tokens ?? ''),
  }));
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Errors>({});

  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setErrors({});
    try {
      if (action.kind === 'disable') {
        await quotaApi.disable(action.policy.id);
      } else {
        const requested = entries.max_requests.trim();
        if (REQUEST_CAP !== null && requested && Number(requested) > REQUEST_CAP) {
          setErrors({ max_requests: `At most ${REQUEST_CAP} requests per day: that is the AI provider's limit.` });
          setBusy(false);
          return;
        }
        const limits = {
          max_requests: entries.max_requests.trim() || null,
          max_input_tokens: entries.max_input_tokens.trim() || null,
          max_output_tokens: entries.max_output_tokens.trim() || null,
        };
        if (action.kind === 'edit') await quotaApi.update(action.policy.id, limits);
        else await quotaApi.create({ ...limits, scope_type: scope, scope_value: scope === 'global' ? null : scopeValue });
      }
      onSaved();
    } catch (error) {
      setErrors(policyErrors(error, 'Could not save the policy. Try again.'));
    } finally {
      setBusy(false);
    }
  }

  const title = action.kind === 'disable' ? 'Disable quota policy'
    : action.kind === 'edit' ? 'Edit quota policy' : 'Create quota policy';
  return (
    <dialog
      ref={dialog} className="ad-modal ad-quota-dialog" aria-labelledby="quota-policy-dialog-title"
      onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}
    >
      <form onSubmit={submit} aria-busy={busy}>
        <div className="ad-modal-header"><h3 id="quota-policy-dialog-title">{title}</h3></div>
        <div className="ad-modal-body">
          {action.kind === 'disable' ? (
            <p>Disable the {scopeLabel(action.policy, names)} policy? Its audit history will be kept.</p>
          ) : (
            <>
              {action.kind === 'edit' && <p className="quota-muted">{scopeLabel(action.policy, names)}</p>}
              {action.kind === 'create' && (
                <>
                  <label className="ad-form-group ad-form-label">
                    Scope
                    <select className="ad-form-input" value={scope} disabled={busy} onChange={event => {
                      setScope(event.target.value as QuotaScope);
                      setScopeValue('');
                      setErrors({});
                    }}>
                      <option value="global">Global</option><option value="user">User</option><option value="role">Role</option>
                    </select>
                    {errors.scope_type && <span className="ad-quota-field-error" role="alert">{errors.scope_type}</span>}
                  </label>
                  {scope !== 'global' && (
                    <label className="ad-form-group ad-form-label">
                      {scope === 'user' ? 'UPM user ID' : 'Role type'}
                      {scope === 'user' ? (
                        <>
                          <input className="ad-form-input" value={scopeValue} onChange={event => setScopeValue(event.target.value)}
                            inputMode="numeric" pattern="[0-9]+" required disabled={busy} aria-invalid={!!errors.scope_value}
                            list="quota-user-options" />
                          <datalist id="quota-user-options">
                            {users.map(user => <option key={user.id} value={String(user.id)}>{user.username}{user.email ? ` (${user.email})` : ''}</option>)}
                          </datalist>
                        </>
                      ) : (
                        <select className="ad-form-input" value={scopeValue} onChange={event => setScopeValue(event.target.value)}
                          required disabled={busy} aria-invalid={!!errors.scope_value}>
                          <option value="">Select a role</option><option value="DEVELOPER">Developer</option>
                          <option value="REVIEWER">Reviewer</option><option value="ADMIN">Administrator</option>
                        </select>
                      )}
                      {errors.scope_value && <span className="ad-quota-field-error" role="alert">{errors.scope_value}</span>}
                    </label>
                  )}
                </>
              )}
              {limitKeys.map(field => (
                <label key={field} className="ad-form-group ad-form-label">
                  {fields[field]}
                  <input className="ad-form-input" value={entries[field]} aria-invalid={!!errors[field]}
                    placeholder="Unlimited" inputMode="numeric" pattern="[0-9]+" disabled={busy}
                    onChange={event => setEntries({ ...entries, [field]: event.target.value })} />
                  {errors[field] && <span className="ad-quota-field-error" role="alert">{errors[field]}</span>}
                </label>
              ))}
              <p className="quota-muted">Leave a limit blank for unlimited. Enter 0 to block usage for that dimension.</p>
            </>
          )}
          {(errors.detail || errors.non_field_errors) &&
            <p className="ad-quota-field-error" role="alert">{errors.detail || errors.non_field_errors}</p>}
        </div>
        <div className="ad-modal-footer">
          <button type="button" className="ad-btn ad-btn-secondary" disabled={busy} onClick={onClose}>Cancel</button>
          <button type="submit" className="ad-btn ad-btn-primary" disabled={busy}>
            {busy ? 'Saving…' : action.kind === 'disable' ? 'Disable policy' : 'Save policy'}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export default function AdminQuotaPolicies({ users = [] }: { users?: QuotaUserHint[] }) {
  const names: Names = Object.fromEntries(users.map(user => [String(user.id), user.username]));
  const [result, setResult] = useState<{ policies: QuotaPolicy[]; audit: QuotaAudit[] } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [version, setVersion] = useState(0);
  const [action, setAction] = useState<Action | null>(null);

  useEffect(() => {
    const request = new AbortController();
    quotaApi.policies(request.signal)
      .then(data => { if (!request.signal.aborted) setResult(data); })
      .catch(cause => {
        if (!request.signal.aborted) {
          const errors = policyErrors(cause, 'Could not load quota policies.');
          setError(Object.values(errors).filter(Boolean).join(' '));
        }
      })
      .finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
  }, [version]);

  function refresh() {
    setError('');
    setLoading(true);
    setVersion(value => value + 1);
  }

  return (
    <div className="ad-quota" aria-busy={loading}>
      <section className="ad-card" aria-labelledby="quota-policy-heading">
        <header className="ad-card-header px-6 py-4 flex flex-wrap items-center justify-between gap-3">
          <h2 id="quota-policy-heading" className="flex items-center gap-2"><Gauge size={19} aria-hidden="true" />Quota policies</h2>
          <div className="ad-quota-table-actions">
            <button type="button" className="ad-btn ad-btn-secondary" onClick={refresh} disabled={loading}>
              <RefreshCw size={15} aria-hidden="true" /> Refresh
            </button>
            <button type="button" className="ad-btn ad-btn-primary" onClick={() => setAction({ kind: 'create' })}>
              <Plus size={15} aria-hidden="true" /> Create policy
            </button>
          </div>
        </header>
        <p className="quota-muted mx-6 my-3">
          Requests per day are limited by the AI provider ({REQUEST_CAP !== null ? <strong>{REQUEST_CAP}</strong> : 'default 50'}); the server refuses a higher value. The narrowest scope wins: user, then role, then global.
        </p>
        {error && <p className="ad-quota-field-error mx-6 my-3" role="alert">{error}</p>}
        {loading && !result && <p className="quota-muted mx-6 my-3" role="status">Loading quota policies…</p>}
        {result && (result.policies.length === 0 ? <p className="quota-muted mx-6 my-3">No quota policies yet.</p> : (
          <div className="quota-table-scroll px-5 pb-4">
            <table className="quota-table">
              <thead><tr>
                <th scope="col">Scope</th>{limitKeys.map(field => <th key={field} scope="col">{fields[field]}</th>)}
                <th scope="col">Status</th><th scope="col">Actions</th>
              </tr></thead>
              <tbody>{result.policies.map(policy => (
                <tr key={policy.id}>
                  <th scope="row">{scopeLabel(policy, names)}</th>
                  {limitKeys.map(field => <td key={field}>{formatLimit(policy[field])}</td>)}
                  <td>{policy.active ? 'Active' : 'Disabled'}</td>
                  <td><div className="ad-quota-table-actions">
                    <button type="button" className="ad-btn ad-btn-secondary" disabled={loading}
                      aria-label={`Edit ${scopeLabel(policy, names)} policy`} onClick={() => setAction({ kind: 'edit', policy })}>Edit</button>
                    <button type="button" className="ad-btn ad-btn-secondary" disabled={loading || !policy.active}
                      aria-label={`Disable ${scopeLabel(policy, names)} policy`} onClick={() => setAction({ kind: 'disable', policy })}>Disable</button>
                  </div></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ))}
      </section>
      {result && <section className="ad-card" aria-labelledby="quota-audit-heading">
        <header className="ad-card-header px-6 py-4"><h2 id="quota-audit-heading">Policy audit history</h2></header>
        <div className="px-6 pb-4">
          {result.audit.length === 0 ? <p className="quota-muted">No policy changes yet.</p>
            : <ul className="ad-quota-audit">{result.audit.map(entry => (
              <li key={entry.id}>
                <details>
                  <summary>{scopeLabel(entry.after, names)} · {entry.action === 'create' ? 'Created'
                    : entry.action === 'update' ? 'Updated' : 'Disabled'} · Policy #{entry.policy_id}</summary>
                  <p>By user {entry.actor_id}{names[String(entry.actor_id)] ? ` (${names[String(entry.actor_id)]})` : ''} · <time dateTime={entry.created_at}>{new Date(entry.created_at).toLocaleString('en')}</time></p>
                  <div className="quota-table-scroll"><table className="quota-table">
                    <thead><tr><th scope="col">Field</th><th scope="col">Before</th><th scope="col">After</th></tr></thead>
                    <tbody>
                      {limitKeys.map(field => <tr key={field}>
                        <th scope="row">{fields[field]}</th>
                        <td>{entry.before ? formatLimit(entry.before[field]) : '—'}</td><td>{formatLimit(entry.after[field])}</td>
                      </tr>)}
                      <tr><th scope="row">Status</th><td>{!entry.before ? '—' : entry.before.active ? 'Active' : 'Disabled'}</td>
                        <td>{entry.after.active ? 'Active' : 'Disabled'}</td></tr>
                    </tbody>
                  </table></div>
                </details>
              </li>
            ))}</ul>}
        </div>
      </section>}
      {action && <PolicyDialog action={action} users={users} names={names} onClose={() => setAction(null)} onSaved={() => {
        setAction(null);
        refresh();
      }} />}
    </div>
  );
}