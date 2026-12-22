import { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle, Copy, Github, KeyRound, RefreshCw, ShieldCheck } from 'lucide-react';
import { f4Api, type BindingUpdate, type F4Binding } from '../../services/f4Api.service';
import { toProblem } from '../../services/testsApi.service';
import { useTestsT } from '../../locales/testsTranslations';
import './F4BindingPanel.css';

interface Props {
  projectId: string;
  initialBinding?: F4Binding | null;
  onConsumeInitialBinding?: () => void;
}

const F4BindingPanel = ({ projectId, initialBinding, onConsumeInitialBinding }: Props) => {
  const { language } = useTestsT();
  const ar = language === 'ar';
  const text = (en: string, arabic: string) => ar ? arabic : en;
  const [binding, setBinding] = useState<F4Binding | null>(null);
  const [secret, setSecret] = useState('');
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState('');
  const ticket = useRef(0);

  const refresh = useCallback(async () => {
    const request = ++ticket.current;
    setBusy(true); setError('');
    try {
      const current = await f4Api.getBinding(projectId);
      if (request === ticket.current) setBinding(current);
    } catch (e) {
      if (request === ticket.current) setError(toProblem(e).code);
    } finally {
      if (request === ticket.current) setBusy(false);
    }
  }, [projectId]);

  useEffect(() => {
    setBinding(null); setSecret(''); setToken(''); setCopied('');
    void refresh();
    return () => { ticket.current++; };
  }, [refresh]);

  useEffect(() => {
    if (initialBinding?.project_id === projectId) {
      ticket.current++;
      const { webhook_secret, ...status } = initialBinding;
      setBinding(status); setBusy(false); setError('');
      if (webhook_secret) setSecret(webhook_secret);
      onConsumeInitialBinding?.();
    }
  }, [initialBinding, onConsumeInitialBinding, projectId]);

  const update = async (change: BindingUpdate) => {
    const request = ++ticket.current;
    setBusy(true); setError(''); setCopied('');
    try {
      const response = await f4Api.updateBinding(projectId, change);
      if (request !== ticket.current) return;
      const { webhook_secret, ...status } = response;
      setBinding(status);
      if (webhook_secret) setSecret(webhook_secret);
      if (change.github_token) setToken('');
    } catch (e) {
      if (request === ticket.current) setError(toProblem(e).code);
    } finally {
      if (request === ticket.current) setBusy(false);
    }
  };

  const copy = async (value: string, kind: string) => {
    try { await navigator.clipboard.writeText(value); setCopied(kind); }
    catch { setCopied(''); setError('clipboard_unavailable'); }
  };

  const errorMessage = error === 'binding_not_ready' ? text('Verify a signed GitHub delivery and enable rollout on the server first.', 'تحقّق من تسليم GitHub موقّع ومن تفعيل الميزة بالخادم أولاً.')
    : error === 'rotation_in_progress' ? text('A previous secret is still in its rotation window.', 'السر السابق ما زال ضمن مهلة التدوير.')
      : error === 'clipboard_unavailable' ? text('Clipboard unavailable. Select and copy the value manually.', 'الحافظة غير متاحة. حدّد القيمة وانسخها يدوياً.')
        : text('Unable to update GitHub settings.', 'تعذّر تحديث إعدادات GitHub.');
  const webhookUrl = binding ? new URL(binding.webhook_path, new URL(import.meta.env.VITE_API_URL || '/', window.location.origin)).href : '';
  const canEnable = !!binding?.rollout_available && !!binding.signed_verified;
  const rotating = !!binding?.previous_secret_expires_at && Date.parse(binding.previous_secret_expires_at) > Date.now();

  return (
    <section className="f4-binding" aria-label={text('Affected tests setup', 'إعداد الاختبارات المتأثرة')}>
      <header className="f4-binding-header">
        <h4><Github size={17} /> {text('Automatic affected tests', 'الاختبارات المتأثرة تلقائياً')}</h4>
        <button type="button" className="f4-binding-action" disabled={busy} onClick={() => void refresh()} aria-label={text('Refresh settings', 'تحديث الإعدادات')}><RefreshCw size={15} /></button>
      </header>
      {error && <p className="f4-binding-error" role="alert">{errorMessage} <code>{error}</code></p>}
      {!binding && <p>{busy ? text('Checking repository…', 'جارٍ التحقق من المستودع…') : text('Connect a GitHub repository to configure automatic tests.', 'اربط مستودع GitHub لإعداد الاختبارات التلقائية.')}</p>}
      {binding && <>
        <div className="f4-binding-status">
          <span><strong>{text('Tracked branch', 'الفرع المتابَع')}</strong><code>{binding.tracked_branch}</code></span>
          <span><strong>{text('Signing', 'التوقيع')}</strong><span>{binding.signed_verified ? text('Verified', 'متحقق') : text('Pending', 'بانتظار التحقق')}</span></span>
          <span><strong>F4</strong><span className={binding.f4_enabled ? 'f4-binding-active' : ''}>{binding.f4_enabled ? text('Enabled', 'مفعّل') : text('Disabled', 'متوقف')}</span></span>
        </div>
        <p>{text('Configure the repository webhook for push events using application/json and the signing secret. GitHub must be able to reach your public API URL.', 'اضبط Webhook المستودع لأحداث push بصيغة application/json مع سر التوقيع. يجب أن يستطيع GitHub الوصول إلى رابط API العام.')}</p>
        <label className="f4-binding-value"><span>{text('Webhook URL', 'رابط Webhook')}</span><code>{webhookUrl}</code><button type="button" className="f4-binding-action" onClick={() => void copy(webhookUrl, 'url')} aria-label={text('Copy webhook URL', 'نسخ رابط Webhook')}>{copied === 'url' ? <CheckCircle size={16} /> : <Copy size={16} />}</button></label>
        {!binding.secret_provisioned && <button type="button" className="f4-binding-action" disabled={busy} onClick={() => void update({ provision_webhook_secret: true })}><KeyRound size={15} />{text('Provision signing secret', 'إنشاء سر التوقيع')}</button>}
        {secret && <div className="f4-binding-secret">
          <p><ShieldCheck size={16} /> {text('Copy this secret now. It cannot be retrieved again.', 'انسخ السر الآن. لا يمكن عرضه مرة أخرى.')}</p>
          <div className="f4-binding-value"><code>{secret}</code><button type="button" className="f4-binding-action" onClick={() => void copy(secret, 'secret')} aria-label={text('Copy signing secret', 'نسخ سر التوقيع')}>{copied === 'secret' ? <CheckCircle size={16} /> : <Copy size={16} />}</button><button type="button" className="f4-binding-action" onClick={() => setSecret('')}>{text('Hide', 'إخفاء')}</button></div>
        </div>}
        {!binding.signed_verified && binding.secret_provisioned && <p>{text('After saving the secret on GitHub, send a signed ping or push, then refresh this status.', 'بعد حفظ السر في GitHub، أرسل ping أو push موقّع ثم حدّث الحالة.')}</p>}
        {!binding.rollout_available && <p>{text('Automatic execution is disabled by the server configuration.', 'التشغيل التلقائي متوقف في إعدادات الخادم.')}</p>}
        <div className="f4-binding-actions">
          <button type="button" className="f4-binding-action f4-binding-primary" disabled={busy || (!binding.f4_enabled && !canEnable)} onClick={() => void update({ f4_enabled: !binding.f4_enabled })}>
            {binding.f4_enabled ? text('Disable automatic tests', 'إيقاف الاختبارات التلقائية') : text('Enable automatic tests', 'تفعيل الاختبارات التلقائية')}
          </button>
          {binding.secret_provisioned && <button type="button" className="f4-binding-action" disabled={busy || rotating} onClick={() => { if (window.confirm(text('Rotate the signing secret?', 'تدوير سر التوقيع؟'))) void update({ rotate_webhook_secret: true }); }}>{text('Rotate secret', 'تدوير السر')}</button>}
          {rotating && <button type="button" className="f4-binding-action" disabled={busy || !binding.current_secret_verified} onClick={() => void update({ retire_previous_secret: true })}>{text('Retire old secret', 'إلغاء السر القديم')}</button>}
        </div>
        {binding.binding_id && <div className="f4-binding-token"><input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} placeholder={text('New GitHub access token', 'رمز GitHub جديد')} aria-label={text('New GitHub access token', 'رمز GitHub جديد')} /><button type="button" className="f4-binding-action" disabled={!token.trim() || busy} onClick={() => void update({ provision_webhook_secret: false, github_token: token.trim() })}>{text('Update token', 'تحديث الرمز')}</button></div>}
      </>}
    </section>
  );
};

export default F4BindingPanel;
