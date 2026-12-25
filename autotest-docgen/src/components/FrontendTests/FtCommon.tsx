/**
 * components/FrontendTests/FtCommon.tsx
 * Small shared pieces of the Feature 6 screens: badges, empty / error states, the authenticated
 * image (an <img src> cannot send the JWT), a lightbox, blob download and a countdown hook.
 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, ImageOff, Loader2, X } from 'lucide-react';
import { useFtT } from '../../locales/frontendTestsTranslations';
import { FtProblem } from '../../types/frontendTests';

// ── badges ──────────────────────────────────────────────────────────────────
const TONE: Record<string, string> = {
  completed: 'ok', passed: 'ok',
  completed_with_issues: 'warn', skipped: 'muted',
  failed: 'bad', environment_error: 'bad',
  queued: 'muted', running: 'busy',
};

export const StatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const { label } = useFtT();
  const tone = TONE[status] ?? 'muted';
  return (
    <span className={`ft-badge ft-badge--${tone}`}>
      {tone === 'busy' && <Loader2 size={12} className="ft-spin" />}
      {label('status', status)}
    </span>
  );
};

export const CheckPill: React.FC<{ status: string }> = ({ status }) => {
  const { label } = useFtT();
  return <span className={`ft-pill ft-pill--${TONE[status] ?? 'muted'}`}>{label('status', status)}</span>;
};

// ── states ──────────────────────────────────────────────────────────────────
export const Loading: React.FC = () => {
  const { t } = useFtT();
  return (
    <div className="ft-empty" role="status">
      <Loader2 className="ft-spin" size={22} />
      <p className="ft-muted">{t('common.loading')}</p>
    </div>
  );
};

/** An empty list is a normal 200, never an error: show this as soon as the first response arrives. */
export const EmptyState: React.FC<{ title: string; text?: string; action?: React.ReactNode; icon?: React.ReactNode }> = ({ title, text, action, icon }) => (
  <div className="ft-empty">
    {icon}
    <h3>{title}</h3>
    {text && <p className="ft-muted">{text}</p>}
    {action}
  </div>
);

/** Full-page state for 403 (no access) and 404 (not found), with a link back. */
export const FullPageState: React.FC<{ kind: 'forbidden' | 'not_found'; backTo: string; backLabel: string }> = ({ kind, backTo, backLabel }) => {
  const { t } = useFtT();
  return (
    <EmptyState
      icon={<AlertCircle size={28} />}
      title={kind === 'forbidden' ? t('state.forbidden.title') : t('state.notFound.title')}
      text={kind === 'forbidden' ? t('state.forbidden.text') : t('state.notFound.text')}
      action={<Link className="ft-btn ft-btn--ghost" to={backTo}>{backLabel}</Link>}
    />
  );
};

/** Message of a problem: the translated sentence of its code, or the generic one. */
export const useProblemText = () => {
  const { t } = useFtT();
  return useCallback(
    (p: FtProblem): string => {
      const key = `err.${p.code}`;
      const translated = t(key);
      return translated === key ? t('err.unknown') : translated;
    },
    [t],
  );
};

export const ProblemBanner: React.FC<{ problem: FtProblem | null; onRetry?: () => void; onDismiss?: () => void }> = ({ problem, onRetry, onDismiss }) => {
  const { t } = useFtT();
  const text = useProblemText();
  if (!problem) return null;
  return (
    <div className="ft-alert" role="alert">
      <AlertCircle size={18} className="ft-alert-icon" />
      <div className="ft-alert-body">
        <div>{text(problem)}</div>
        <div className="ft-alert-meta">
          <code>{problem.code}</code>
          {problem.status > 0 && <code>HTTP {problem.status}</code>}
        </div>
      </div>
      {onRetry && <button type="button" className="ft-btn ft-btn--ghost ft-btn--sm" onClick={onRetry}>{t('common.retry')}</button>}
      {onDismiss && <button type="button" className="ft-icon-btn" onClick={onDismiss} aria-label={t('common.dismiss')}><X size={16} /></button>}
    </div>
  );
};

// ── authenticated image ─────────────────────────────────────────────────────
/**
 * Loads an artifact as an authenticated blob and shows it through an object URL (revoked on unmount).
 * Mount it only when the image is needed (page expanded) so nothing is fetched for collapsed pages.
 */
export const AuthBlobImage: React.FC<{
  load: () => Promise<Blob>;
  alt: string;
  onExpired?: () => void;
  onOpen?: (url: string) => void;
}> = ({ load, alt, onExpired, onOpen }) => {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const loadRef = useRef(load);
  loadRef.current = load;
  const expiredRef = useRef(onExpired);
  expiredRef.current = onExpired;

  useEffect(() => {
    let cancelled = false;
    let objectUrl: string | null = null;
    loadRef
      .current()
      .then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch((e) => {
        if (cancelled) return;
        if (e instanceof FtProblem && e.status === 410) expiredRef.current?.();
        setFailed(true);
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, []);

  if (failed) return <div className="ft-img-broken" role="img" aria-label={alt}><ImageOff size={22} /></div>;
  if (!url) return <div className="ft-img-loading"><Loader2 size={18} className="ft-spin" /></div>;
  return (
    <img
      className="ft-shot"
      src={url}
      alt={alt}
      onClick={() => onOpen?.(url)}
      style={onOpen ? { cursor: 'zoom-in' } : undefined}
    />
  );
};

export const Lightbox: React.FC<{ src: string | null; onClose: () => void }> = ({ src, onClose }) => {
  const { t } = useFtT();
  useEffect(() => {
    if (!src) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [src, onClose]);
  if (!src) return null;
  return (
    <div className="ft-lightbox" onClick={onClose} role="dialog" aria-modal="true">
      <button type="button" className="ft-icon-btn ft-lightbox-close" onClick={onClose} aria-label={t('common.close')}><X size={20} /></button>
      <img src={src} alt="" onClick={(e) => e.stopPropagation()} />
    </div>
  );
};

// ── helpers ─────────────────────────────────────────────────────────────────
export const downloadBlob = (blob: Blob, filename: string) => {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};

/** Counts down from `seconds` to 0 (used for the 429 Retry-After). Call start(n) to (re)start it. */
export const useCountdown = () => {
  const [left, setLeft] = useState(0);
  useEffect(() => {
    if (left <= 0) return;
    const id = window.setTimeout(() => setLeft((n) => n - 1), 1000);
    return () => window.clearTimeout(id);
  }, [left]);
  const start = useCallback((seconds: number) => setLeft(Math.max(0, Math.ceil(seconds))), []);
  return { left, start };
};