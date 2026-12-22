/**
 * components/QuotaMeter.tsx
 * A compact ring for the page header (next to the language button) that shows how much of the daily AI quota is used.
 *  - the ring fills with the worst share among requests / input tokens / output tokens,
 *  - green below 80 %, amber (pulsing, one toast) from 80 %, red with a lock at 100 %,
 *  - a neutral ring with ∞ when no limit applies (no policy) and a neutral gauge when the usage cannot be read,
 *  - a click opens the full details page (/dashboard/ai-usage).
 * Data: GET /api/analysis/quota/me/ (quotaApi.me). It reloads every 30 s while the tab is visible, when the tab comes
 * back to the front, and shortly after a POST to /api/analysis/ (see the `quota:refresh` event in apiClient).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Gauge, Lock } from 'lucide-react';
import { useLanguage } from '../context/LanguageContext';
import { useToast } from './Toast/Toast';
import { quotaApi, quotaDimensions, type QuotaDimension, type QuotaNumber, type QuotaSnapshot } from '../services/quotaApi';
import './Quota.css';

export const QUOTA_REFRESH_EVENT = 'quota:refresh';

const POLL_MS = 30_000;
/** after an AI call starts, the model usage is counted a little later: look again a few times */
const AFTER_ACTION_MS = [4_000, 15_000, 40_000];
const RADIUS = 15.5;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

type Level = 'none' | 'ok' | 'warn' | 'full' | 'unknown';

const labels = {
  en: {
    unknown: 'AI usage: unavailable. Click for details.',
    none: 'AI usage: no daily limit. Click for details.',
    ok: (p: number, d: string) => `AI usage today: ${p}% of ${d}. Click for details.`,
    warn: (p: number, d: string) => `AI usage is high: ${p}% of ${d}. Click for details.`,
    full: 'Daily AI limit reached. Click for details.',
    requests: 'requests', input_tokens: 'input tokens', output_tokens: 'output tokens',
    warnTitle: 'You used 80% of your daily AI limit',
    warnBody: 'New AI requests will be refused when it reaches 100%.',
    fullTitle: 'Daily AI limit reached',
    fullBody: 'New AI requests are refused until the counters reset.',
  },
  ar: {
    unknown: 'استهلاك الذكاء الاصطناعي غير متاح. اضغط للتفاصيل.',
    none: 'استهلاك الذكاء الاصطناعي: بلا حد يومي. اضغط للتفاصيل.',
    ok: (p: number, d: string) => `استهلاك اليوم: ${p}% من ${d}. اضغط للتفاصيل.`,
    warn: (p: number, d: string) => `الاستهلاك مرتفع: ${p}% من ${d}. اضغط للتفاصيل.`,
    full: 'بلغت الحد اليومي للذكاء الاصطناعي. اضغط للتفاصيل.',
    requests: 'الطلبات', input_tokens: 'توكنات الإدخال', output_tokens: 'توكنات الإخراج',
    warnTitle: 'استهلكت 80% من حصتك اليومية للذكاء الاصطناعي',
    warnBody: 'ستُرفض الطلبات الجديدة عند الوصول إلى 100%.',
    fullTitle: 'بلغت الحد اليومي للذكاء الاصطناعي',
    fullBody: 'تُرفض طلبات الذكاء الاصطناعي الجديدة حتى تتجدد الحصة.',
  },
};

const toNumber = (amount: QuotaNumber | null) => (amount === null ? null : Number(amount));

/** Share of the limit used, or null without a limit. A limit of 0 blocks everything, so it counts as full. */
function ratioOf(snapshot: QuotaSnapshot, dimension: QuotaDimension): number | null {
  const limit = toNumber(snapshot.limits[dimension]);
  const used = toNumber(snapshot.used[dimension]);
  if (limit === null || used === null) return null;
  return limit <= 0 ? 1 : used / limit;
}

/** The fullest dimension decides the ring. */
function worst(snapshot: QuotaSnapshot): { ratio: number | null; dimension: QuotaDimension } {
  let best: { ratio: number | null; dimension: QuotaDimension } = { ratio: null, dimension: 'requests' };
  for (const dimension of quotaDimensions) {
    const ratio = ratioOf(snapshot, dimension);
    if (ratio !== null && (best.ratio === null || ratio > best.ratio)) best = { ratio, dimension };
  }
  return best;
}

function useQuotaSnapshot() {
  const [snapshot, setSnapshot] = useState<QuotaSnapshot | null>(null);
  const [failed, setFailed] = useState(false);
  const controller = useRef<AbortController | null>(null);

  const load = useCallback(() => {
    controller.current?.abort();
    const request = new AbortController();
    controller.current = request;
    quotaApi.me(request.signal)
      .then((data) => { if (!request.signal.aborted) { setSnapshot(data); setFailed(false); } })
      .catch(() => { if (!request.signal.aborted) setFailed(true); });
  }, []);

  useEffect(() => {
    load();
    const timers: number[] = [];
    const poll = window.setInterval(() => { if (!document.hidden) load(); }, POLL_MS);
    const onVisible = () => { if (!document.hidden) load(); };
    const onAction = () => {
      timers.forEach((id) => window.clearTimeout(id));
      timers.length = 0;
      AFTER_ACTION_MS.forEach((ms) => timers.push(window.setTimeout(load, ms)));
    };
    document.addEventListener('visibilitychange', onVisible);
    window.addEventListener(QUOTA_REFRESH_EVENT, onAction);
    return () => {
      controller.current?.abort();
      window.clearInterval(poll);
      timers.forEach((id) => window.clearTimeout(id));
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener(QUOTA_REFRESH_EVENT, onAction);
    };
  }, [load]);

  return { snapshot, failed };
}

interface Props {
  /** `ft` is the smaller button of the frontend-tests pages; `header` matches the dashboard header buttons */
  variant?: 'header' | 'ft';
}

export default function QuotaMeter({ variant = 'header' }: Props) {
  const navigate = useNavigate();
  const { language } = useLanguage();
  const { showToast } = useToast();
  const text = labels[language];
  const { snapshot, failed } = useQuotaSnapshot();

  const { level, percent, dimension } = useMemo(() => {
    if (!snapshot) return { level: 'unknown' as Level, percent: 0, dimension: 'requests' as QuotaDimension };
    const { ratio, dimension: fullest } = worst(snapshot);
    if (ratio === null) return { level: 'none' as Level, percent: 0, dimension: fullest };
    const lvl: Level = ratio >= 1 ? 'full' : ratio >= 0.8 ? 'warn' : 'ok';
    return { level: lvl, percent: Math.min(100, Math.floor(ratio * 100)), dimension: fullest };
  }, [snapshot]);

  // the ring grows from empty on the first paint, then follows every new value
  const [shown, setShown] = useState(0);
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => setShown(percent));
    return () => window.cancelAnimationFrame(frame);
  }, [percent]);

  // one warning per level and per day-window (survives re-renders and page changes inside the tab)
  const windowId = snapshot?.window.resets_at;
  useEffect(() => {
    if (!windowId || (level !== 'warn' && level !== 'full')) return;
    const key = `quota-meter-alert:${windowId}:${level}`;
    try {
      if (sessionStorage.getItem(key)) return;
      sessionStorage.setItem(key, '1');
    } catch { /* storage can be unavailable: then the toast simply repeats */ }
    showToast(level === 'full'
      ? { type: 'error', title: text.fullTitle, message: text.fullBody, duration: 8000 }
      : { type: 'warning', title: text.warnTitle, message: text.warnBody, duration: 8000 });
  }, [level, windowId, showToast, text]);

  const dimensionName = text[dimension];
  const title = level === 'unknown' || (failed && !snapshot) ? text.unknown
    : level === 'none' ? text.none
    : level === 'full' ? text.full
    : level === 'warn' ? text.warn(percent, dimensionName)
    : text.ok(percent, dimensionName);

  const base = variant === 'ft' ? 'ft-icon-btn' : 'unified-theme-toggle';
  const state = level === 'unknown' ? 'none' : level;

  return (
    <button
      type="button"
      className={`${base} quota-meter quota-meter--${state} quota-meter--${variant}`}
      title={title}
      aria-label={title}
      onClick={() => navigate('/dashboard/ai-usage')}
    >
      <svg className="quota-meter-ring" viewBox="0 0 36 36" aria-hidden="true" focusable="false">
        <circle className="quota-meter-track" cx="18" cy="18" r={RADIUS} fill="none" strokeWidth="3" />
        <circle
          className="quota-meter-fill"
          cx="18" cy="18" r={RADIUS} fill="none" strokeWidth="3" strokeLinecap="round"
          transform="rotate(-90 18 18)"
          strokeDasharray={CIRCUMFERENCE}
          strokeDashoffset={level === 'none' || level === 'unknown' ? CIRCUMFERENCE : CIRCUMFERENCE * (1 - shown / 100)}
        />
      </svg>
      <span className="quota-meter-label" aria-hidden="true">
        {level === 'full' ? <Lock size={variant === 'ft' ? 11 : 13} />
          : level === 'none' ? '∞'
          : level === 'unknown' ? <Gauge size={variant === 'ft' ? 11 : 13} />
          : <bdi>{percent}</bdi>}
      </span>
    </button>
  );
}
