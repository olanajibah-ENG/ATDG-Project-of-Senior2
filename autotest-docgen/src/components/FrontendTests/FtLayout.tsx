/**
 * components/FrontendTests/FtLayout.tsx
 * Page frame of the Feature 6 screens: top bar (back to the Dashboard, language, theme),
 * breadcrumb, the "demo data" banner when the mock is on, and the scoped styles (FrontendTests.css).
 */
import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowLeft, ChevronRight, FlaskConical, Info, Moon, Sun } from 'lucide-react';
import { useLanguage } from '../../context/LanguageContext';
import { useFtT } from '../../locales/frontendTestsTranslations';
import { USE_FRONTEND_TESTS_MOCK } from '../../services/frontendTestsApi.service';
import '../../FrontendTests.css';
import QuotaMeter from '../QuotaMeter';

export interface Crumb {
  label: string;
  to?: string;
}

const FtLayout: React.FC<{ crumbs?: Crumb[]; title: string; subtitle?: string; actions?: React.ReactNode; children: React.ReactNode }> = ({
  crumbs = [] as Crumb[], title, subtitle, actions, children,
}) => {
  const navigate = useNavigate();
  const { language, setLanguage } = useLanguage();
  const { t } = useFtT();
  const [dark, setDark] = useState(() => {
    const saved = localStorage.getItem('theme');
    return saved ? saved === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
  });
  const rtl = language === 'ar';

  return (
    <div className={`ft-root ${dark ? 'dark' : 'light'}`} dir={rtl ? 'rtl' : 'ltr'}>
      <header className="ft-topbar">
        <button type="button" className="ft-btn ft-btn--ghost ft-btn--sm" onClick={() => navigate('/dashboard')}>
          <ArrowLeft size={16} style={rtl ? { transform: 'scaleX(-1)' } : undefined} />
          {t('layout.backToDashboard')}
        </button>
        <div className="ft-topbar-title"><FlaskConical size={18} /> {t('layout.brand')}</div>
        <div className="ft-grow" />
        <QuotaMeter variant="ft" />
        <button type="button" className="ft-btn ft-btn--ghost ft-btn--sm" onClick={() => setLanguage(language === 'en' ? 'ar' : 'en')}>
          {language === 'en' ? 'AR' : 'EN'}
        </button>
        <button
          type="button"
          className="ft-icon-btn"
          aria-label={t('layout.theme')}
          onClick={() => setDark((d) => { localStorage.setItem('theme', d ? 'light' : 'dark'); return !d; })}
        >
          {dark ? <Sun size={16} /> : <Moon size={16} />}
        </button>
      </header>

      <main className="ft-page">
        {USE_FRONTEND_TESTS_MOCK && (
          <div className="ft-banner"><Info size={16} /> {t('layout.demo')}</div>
        )}

        {crumbs.length > 0 && (
          <nav className="ft-crumbs" aria-label="breadcrumb">
            {crumbs.map((c, i) => (
              <React.Fragment key={`${c.label}-${i}`}>
                {i > 0 && <ChevronRight size={14} className="ft-crumb-sep" style={rtl ? { transform: 'scaleX(-1)' } : undefined} />}
                {c.to ? <Link to={c.to}>{c.label}</Link> : <span>{c.label}</span>}
              </React.Fragment>
            ))}
          </nav>
        )}

        <div className="ft-pagehead">
          <div>
            <h1 className="ft-h1">{title}</h1>
            {subtitle && <p className="ft-muted">{subtitle}</p>}
          </div>
          {actions && <div className="ft-actions">{actions}</div>}
        </div>

        {children}
      </main>
    </div>
  );
};

export default FtLayout;