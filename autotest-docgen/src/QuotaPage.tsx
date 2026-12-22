/**
 * QuotaPage.tsx   route:  /dashboard/ai-usage
 * The user's own AI usage today: limit / used / remaining of requests, input tokens and output tokens, a warning
 * from 80 % and a "limit reached" state at 100 %, and when the day's window resets (UTC).
 * GET /api/analysis/quota/me/ (see config/api.config.ts). Reloads itself every 30 s while the tab is visible.
 */
import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, Moon, Sun } from 'lucide-react';
import { QuotaUsagePanel } from './components/QuotaUsage';
import { useLanguage } from './context/LanguageContext';

const text = {
  en: {
    title: 'AI usage', subtitle: 'Your daily allowance of AI requests and tokens.', back: 'Dashboard', theme: 'Toggle theme',
    help1: 'The limits are set by the administrator and count one day at a time.',
    help2: 'A request that would go over a limit is refused before it is sent.',
    help3: 'The counters start again at the reset time shown in the table (UTC).',
  },
  ar: {
    title: 'استهلاك الذكاء الاصطناعي', subtitle: 'حصتك اليومية من طلبات الذكاء الاصطناعي والتوكنات.', back: 'لوحة التحكم', theme: 'تبديل المظهر',
    help1: 'الحدود يضعها المسؤول وتُحسب لكل يوم على حدة.',
    help2: 'الطلب الذي سيتجاوز الحد يُرفض قبل إرساله.',
    help3: 'تبدأ العدّادات من جديد عند وقت التجديد الظاهر في الجدول (UTC).',
  },
};

/** Home page of the signed-in role (the token carries role_type). */
function homeRoute(): string {
  try {
    const payload = JSON.parse(atob((localStorage.getItem('access_token') ?? '').split('.')[1]));
    const role = String(payload?.role_type ?? '').toLowerCase();
    if (role === 'reviewer') return '/reviewer';
    if (role === 'admin') return '/admin';
  } catch { /* fall back to the developer dashboard */ }
  return '/dashboard';
}

const QuotaPage: React.FC = () => {
  const navigate = useNavigate();
  const { language, setLanguage } = useLanguage();
  const t = text[language];
  const [dark, setDark] = useState(() => {
    const saved = localStorage.getItem('theme');
    return saved ? saved === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
  });
  const rtl = language === 'ar';

  return (
    <div className={`quota-page ${dark ? 'dark' : 'light'}`} dir={rtl ? 'rtl' : 'ltr'}>
      <header className="quota-page-bar">
        <button type="button" className="quota-btn" onClick={() => navigate(homeRoute())}>
          <ArrowLeft size={14} style={rtl ? { transform: 'scaleX(-1)' } : undefined} /> {t.back}
        </button>
        <div className="quota-grow" />
        <button type="button" className="quota-btn" onClick={() => setLanguage(language === 'en' ? 'ar' : 'en')}>{language === 'en' ? 'AR' : 'EN'}</button>
        <button
          type="button"
          className="quota-btn"
          aria-label={t.theme}
          onClick={() => setDark((d) => { localStorage.setItem('theme', d ? 'light' : 'dark'); return !d; })}
        >
          {dark ? <Sun size={15} /> : <Moon size={15} />}
        </button>
      </header>

      <main className="quota-page-main">
        <h1>{t.title}</h1>
        <p className="quota-muted">{t.subtitle}</p>
        <QuotaUsagePanel refreshMs={30000} />
        <ul className="quota-page-help">
          <li>{t.help1}</li>
          <li>{t.help2}</li>
          <li>{t.help3}</li>
        </ul>
      </main>
    </div>
  );
};

export default QuotaPage;