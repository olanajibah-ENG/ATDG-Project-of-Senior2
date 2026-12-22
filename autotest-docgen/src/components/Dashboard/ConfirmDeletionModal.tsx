import React from 'react';
import { AlertTriangle, X } from 'lucide-react';

/**
 * "This upload deletes files: do you agree?" Shown BEFORE anything is saved, in two cases:
 *   - the browser compared the ZIP with the project's latest version and found files that are not in the ZIP
 *   - the back end refused the upload with code "mass_deletion" (half the project or more)
 * "Delete them and continue" uploads with confirm_deletions=true. "Cancel" uploads nothing: the project stays
 * exactly as it is (a ZIP upload cannot keep the missing files: it always replaces the whole project).
 * Reuses the .pf-* window styles of the create / edit project windows (Dashboard.css).
 */
const ConfirmDeletionModal: React.FC<{
    /** paths of the files the upload would delete */
    files: string[];
    /** hint of the back end when the ZIP seems to have a different top folder (mass_deletion only) */
    topFolder?: { top_folder: string; zip_has_it: boolean } | null;
    onConfirm: () => void;
    onCancel: () => void;
    isDark?: boolean;
    lang?: string;
}> = ({ files, topFolder, onConfirm, onCancel, isDark = false, lang = 'en' }) => {
    const ar = lang === 'ar';
    const SHOWN = 50;
    const hint = topFolder ?? null;

    const hintText = hint
        ? hint.zip_has_it
            ? ar
                ? `يبدو أن الـ ZIP يحتوي على مجلد خارجي إضافي "${hint.top_folder}" لم يكن في الإصدار السابق.`
                : `The ZIP seems to have an extra top folder "${hint.top_folder}" that the previous version did not have.`
            : ar
                ? `يبدو أن الـ ZIP ينقصه المجلد الخارجي "${hint.top_folder}" الموجود في الإصدار السابق: اضغط المجلد نفسه وليس محتوياته.`
                : `The ZIP seems to be missing the top folder "${hint.top_folder}" that the previous version had: zip the folder itself, not its contents.`
        : null;

    return (
        <div className="pf-overlay" style={{ zIndex: 10000 }} onClick={onCancel}>
            <div
                className={`pf-modal ${isDark ? 'dark' : 'light'}`}
                dir={ar ? 'rtl' : 'ltr'}
                onClick={(e) => e.stopPropagation()}
            >
                <div className="pf-header">
                    <div className="pf-header-icon">
                        <AlertTriangle size={20} />
                    </div>
                    <div className="pf-header-text">
                        <h2 className="pf-title">{ar ? 'هذا الرفع سيحذف ملفات من المشروع' : 'This upload will delete files from the project'}</h2>
                        <p className="pf-subtitle">
                            {ar
                                ? `لم يُحفظ شيء بعد. هل توافق على حذف ${files.length} ملف من الإصدار السابق؟ إذا ألغيت يبقى المشروع كما هو.`
                                : `Nothing has been saved yet. Do you agree to delete ${files.length} file(s) of the previous version? If you cancel, the project stays as it is.`}
                        </p>
                    </div>
                    <button className="pf-close-btn" onClick={onCancel} title={ar ? 'إغلاق' : 'Close'}>
                        <X size={18} />
                    </button>
                </div>

                <div className="pf-body">
                    {hintText && (
                        <div className="pf-error-banner">
                            <AlertTriangle size={14} />
                            {hintText}
                        </div>
                    )}

                    {files.length > 0 && (
                        <div className="pf-field">
                            <label className="pf-label">{ar ? 'الملفات التي ستُحذف' : 'Files that would be deleted'}</label>
                            <ul
                                dir="ltr"
                                style={{
                                    maxHeight: 220,
                                    overflowY: 'auto',
                                    margin: 0,
                                    padding: '8px 12px 8px 28px',
                                    borderRadius: 8,
                                    border: '1px solid rgba(128,128,128,0.35)',
                                    fontFamily: 'monospace',
                                    fontSize: 12,
                                    textAlign: 'left',
                                }}
                            >
                                {files.slice(0, SHOWN).map((f) => (
                                    <li key={f}>{f}</li>
                                ))}
                            </ul>
                            {files.length > SHOWN && (
                                <span className="pf-hint">
                                    {ar ? `... و${files.length - SHOWN} ملف آخر` : `... and ${files.length - SHOWN} more`}
                                </span>
                            )}
                        </div>
                    )}

                    <div className="pf-actions">
                        <button type="button" className="pf-btn-cancel" onClick={onCancel}>
                            {ar ? 'لا، إلغاء الرفع' : 'No, cancel the upload'}
                        </button>
                        <button type="button" className="pf-btn-submit" onClick={onConfirm}>
                            {ar ? 'نعم، احذفها وكمّل' : 'Yes, delete them and continue'}
                        </button>
                    </div>
                </div>
            </div>
        </div>
    );
};

export default ConfirmDeletionModal;