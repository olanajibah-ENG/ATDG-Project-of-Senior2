import { useEffect, useState } from 'react';
import { Gauge, RefreshCw } from 'lucide-react';
import { useLanguage } from '../context/LanguageContext';
import { quotaApi, quotaDimensions, type QuotaNumber, type QuotaSnapshot } from '../services/quotaApi';
import './Quota.css';

const labels = {
  en: {
    title: 'Daily AI quota', refresh: 'Refresh usage', loading: 'Loading usage…',
    unavailable: 'Unavailable', unreachable: 'Quota details are unavailable.', unlimited: 'Unlimited',
    resource: 'Resource', limit: 'Limit', used: 'Used', remaining: 'Remaining', reset: 'Resets',
    requests: 'Requests', input_tokens: 'Input tokens', output_tokens: 'Output tokens',
    // added: how close the user is to each limit
    usage: 'Usage', exceededTitle: 'Daily AI limit reached', policy: 'Applied policy', hours: 'h', minutes: 'min', inTime: 'in',
    warn: 'You have used more than 80% of a daily limit.',
    full: 'A daily limit is reached. New AI requests are refused until the counters reset.',
  },
  ar: {
    title: 'حصة الذكاء الاصطناعي اليومية', refresh: 'تحديث الاستهلاك', loading: 'جاري تحميل الاستهلاك…',
    unavailable: 'غير متاح', unreachable: 'تفاصيل الحصة غير متاحة حالياً.', unlimited: 'غير محدود',
    resource: 'المورد', limit: 'الحد', used: 'المستهلك', remaining: 'المتبقي', reset: 'تتجدد الحصة',
    requests: 'الطلبات', input_tokens: 'توكنات الإدخال', output_tokens: 'توكنات الإخراج',
    usage: 'نسبة الاستهلاك', exceededTitle: 'بلغت حدّك اليومي للذكاء الاصطناعي', policy: 'السياسة المطبّقة', hours: 'س', minutes: 'د', inTime: 'بعد',
    warn: 'استهلكت أكثر من 80% من أحد الحدود اليومية.',
    full: 'بلغت أحد الحدود اليومية. تُرفض طلبات الذكاء الاصطناعي الجديدة حتى تتجدد الحصة.',
  },
};

// ── how close to the limit (the amounts can be strings when they are too big for a JS number) ──
type Level = 'none' | 'ok' | 'warn' | 'full';
const toNumber = (amount: QuotaNumber | null) => (amount === null ? null : Number(amount));

/** Share of the limit used, or null when there is no limit. A limit of 0 blocks usage, so it counts as full. */
function usedRatio(snapshot: QuotaSnapshot, dimension: (typeof quotaDimensions)[number]): number | null {
  const limit = toNumber(snapshot.limits[dimension]);
  const used = toNumber(snapshot.used[dimension]);
  if (limit === null || used === null) return null;
  return limit <= 0 ? 1 : used / limit;
}
const levelOf = (ratio: number | null): Level => (ratio === null ? 'none' : ratio >= 1 ? 'full' : ratio >= 0.8 ? 'warn' : 'ok');
function overallLevel(snapshot: QuotaSnapshot): Level {
  const levels = quotaDimensions.map(dimension => levelOf(usedRatio(snapshot, dimension)));
  return levels.includes('full') ? 'full' : levels.includes('warn') ? 'warn' : levels.includes('ok') ? 'ok' : 'none';
}

interface DetailsProps {
  snapshot: QuotaSnapshot | null;
  /** headed "daily limit reached" (used when a job was blocked by the quota) */
  exceeded?: boolean;
  /** hides the applied-policy line */
  compact?: boolean;
}

export function QuotaUsageDetails({ snapshot, exceeded = false, compact = false }: DetailsProps) {
  const { language } = useLanguage();
  const text = labels[language];
  if (!snapshot) return <p className="quota-muted">{text.unreachable}</p>;

  const numbers = new Intl.NumberFormat(language);
  const display = (amount: QuotaNumber | null, empty: string) =>
    amount === null ? empty : numbers.format(typeof amount === 'string' ? BigInt(amount) : amount);
  const resetDate = new Date(snapshot.window.resets_at);
  const reset = new Intl.DateTimeFormat(language, {
    timeZone: 'UTC', year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit',
    minute: '2-digit', hourCycle: 'h23',
  }).format(resetDate);

  const minutesLeft = Math.ceil((resetDate.getTime() - Date.now()) / 60000);
  const timeLeft = Number.isFinite(minutesLeft) && minutesLeft > 0
    ? `${text.inTime} ${Math.floor(minutesLeft / 60)} ${text.hours} ${minutesLeft % 60} ${text.minutes}` : '';
  const level = exceeded ? 'full' : overallLevel(snapshot);

  return (
    <div className={`quota-details quota-details--${level}`}>
      {exceeded && <p className="quota-heading-exceeded">{text.exceededTitle}</p>}
      {level === 'full' && <p className="quota-banner quota-banner--full" role="alert">{text.full}</p>}
      {level === 'warn' && <p className="quota-banner quota-banner--warn" role="status">{text.warn}</p>}
      <div className="quota-table-scroll">
        <table className="quota-table">
          <thead><tr>
            <th scope="col">{text.resource}</th><th scope="col">{text.limit}</th>
            <th scope="col">{text.used}</th><th scope="col">{text.remaining}</th>
            <th scope="col">{text.usage}</th>
          </tr></thead>
          <tbody>{quotaDimensions.map(dimension => {
            const ratio = usedRatio(snapshot, dimension);
            const percent = ratio === null ? null : Math.min(100, Math.round(ratio * 100));
            return (
              <tr key={dimension}>
                <th scope="row">{text[dimension]}</th>
                <td>{display(snapshot.limits[dimension], text.unlimited)}</td>
                <td>{display(snapshot.used[dimension], text.unavailable)}</td>
                <td>{display(snapshot.remaining[dimension], snapshot.limits[dimension] === null
                  ? text.unlimited : text.unavailable)}</td>
                <td>{percent === null ? '—' : (
                  <div className="quota-usage-cell">
                    <div className={`quota-bar quota-bar--${levelOf(ratio)}`} role="progressbar" aria-label={text[dimension]}
                      aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
                      <div className="quota-bar-fill" style={{ width: `${percent}%` }} />
                    </div>
                    <span>{percent}%</span>
                  </div>
                )}</td>
              </tr>
            );
          })}</tbody>
        </table>
      </div>
      <p className="quota-muted">
        {text.reset} <time dateTime={snapshot.window.resets_at}>{reset} <bdi>UTC</bdi></time>
        {timeLeft && <> · {timeLeft}</>}
      </p>
      {!compact && snapshot.effective_policy && (
        <p className="quota-muted">{text.policy}: <bdi>{snapshot.effective_policy.source}</bdi></p>
      )}
    </div>
  );
}

interface PanelProps {
  /** reload every N ms while the tab is visible (0 = only when the user presses refresh) */
  refreshMs?: number;
  compact?: boolean;
  exceeded?: boolean;
}

export function QuotaUsagePanel({ refreshMs = 0, compact = false, exceeded = false }: PanelProps = {}) {
  const { language } = useLanguage();
  const text = labels[language];
  const [snapshot, setSnapshot] = useState<QuotaSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const request = new AbortController();
    quotaApi.me(request.signal)
      .then(data => { if (!request.signal.aborted) setSnapshot(data); })
      .catch(() => { if (!request.signal.aborted) setSnapshot(null); })
      .finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
  }, [refresh]);

  // quiet automatic reload: no loading flicker, and not while the tab is hidden
  useEffect(() => {
    if (refreshMs <= 0) return;
    const timer = window.setInterval(() => { if (!document.hidden) setRefresh(value => value + 1); }, refreshMs);
    return () => window.clearInterval(timer);
  }, [refreshMs]);

  return (
    <section className={`quota-panel${compact ? ' quota-panel--compact' : ''}`} aria-labelledby="daily-quota-heading" aria-busy={loading}>
      <header className="quota-heading">
        <h2 id="daily-quota-heading"><Gauge size={19} aria-hidden="true" />{text.title}</h2>
        <button type="button" className="quota-refresh" disabled={loading} onClick={() => {
          setLoading(true);
          setRefresh(value => value + 1);
        }}><RefreshCw size={15} aria-hidden="true" />{text.refresh}</button>
      </header>
      {loading && !snapshot ? <p className="quota-muted" role="status">{text.loading}</p>
        : <QuotaUsageDetails snapshot={snapshot} exceeded={exceeded} compact={compact} />}
    </section>
  );
}