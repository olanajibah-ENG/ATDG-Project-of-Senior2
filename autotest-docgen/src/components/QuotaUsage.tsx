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
  },
  ar: {
    title: 'حصة الذكاء الاصطناعي اليومية', refresh: 'تحديث الاستهلاك', loading: 'جاري تحميل الاستهلاك…',
    unavailable: 'غير متاح', unreachable: 'تفاصيل الحصة غير متاحة حالياً.', unlimited: 'غير محدود',
    resource: 'المورد', limit: 'الحد', used: 'المستهلك', remaining: 'المتبقي', reset: 'تتجدد الحصة',
    requests: 'الطلبات', input_tokens: 'توكنات الإدخال', output_tokens: 'توكنات الإخراج',
  },
};

export function QuotaUsageDetails({ snapshot }: { snapshot: QuotaSnapshot | null }) {
  const { language } = useLanguage();
  const text = labels[language];
  if (!snapshot) return <p className="quota-muted">{text.unreachable}</p>;

  const numbers = new Intl.NumberFormat(language);
  const display = (amount: QuotaNumber | null, empty: string) =>
    amount === null ? empty : numbers.format(typeof amount === 'string' ? BigInt(amount) : amount);
  const reset = new Intl.DateTimeFormat(language, {
    timeZone: 'UTC', year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit',
    minute: '2-digit', hourCycle: 'h23',
  }).format(new Date(snapshot.window.resets_at));

  return (
    <div className="quota-details">
      <div className="quota-table-scroll">
        <table className="quota-table">
          <thead><tr>
            <th scope="col">{text.resource}</th><th scope="col">{text.limit}</th>
            <th scope="col">{text.used}</th><th scope="col">{text.remaining}</th>
          </tr></thead>
          <tbody>{quotaDimensions.map(dimension => (
            <tr key={dimension}>
              <th scope="row">{text[dimension]}</th>
              <td>{display(snapshot.limits[dimension], text.unlimited)}</td>
              <td>{display(snapshot.used[dimension], text.unavailable)}</td>
              <td>{display(snapshot.remaining[dimension], snapshot.limits[dimension] === null
                ? text.unlimited : text.unavailable)}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <p className="quota-muted">
        {text.reset} <time dateTime={snapshot.window.resets_at}>{reset} <bdi>UTC</bdi></time>
      </p>
    </div>
  );
}

export function QuotaUsagePanel() {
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

  return (
    <section className="quota-panel" aria-labelledby="daily-quota-heading" aria-busy={loading}>
      <header className="quota-heading">
        <h2 id="daily-quota-heading"><Gauge size={19} aria-hidden="true" />{text.title}</h2>
        <button type="button" className="quota-refresh" disabled={loading} onClick={() => {
          setLoading(true);
          setRefresh(value => value + 1);
        }}><RefreshCw size={15} aria-hidden="true" />{text.refresh}</button>
      </header>
      {loading && !snapshot ? <p className="quota-muted" role="status">{text.loading}</p>
        : <QuotaUsageDetails snapshot={snapshot} />}
    </section>
  );
}
