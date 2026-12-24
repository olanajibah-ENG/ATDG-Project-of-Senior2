/**
 * locales/frontendTestsTranslations.ts
 * Text of the Feature 6 screens (frontend testing of a live website), English + Arabic.
 *   t('some.key', { n: 3 })        UI text, {n} placeholders
 *   label('status', 'completed')   translate a back-end value (status, mode, viewport, action, check, ai, skip);
 *                                  an unknown value is humanized, never shown as a raw key
 */
import { useCallback } from 'react';
import { useLanguage } from '../context/LanguageContext';

const en: Record<string, string> = {
  // common
  'common.loading': 'Loading...', 'common.retry': 'Retry', 'common.dismiss': 'Dismiss', 'common.close': 'Close',
  'common.cancel': 'Cancel', 'common.remove': 'Remove', 'common.viewDetails': 'View details', 'common.loadMore': 'Load more',
  'common.yes': 'yes', 'common.no': 'no', 'common.optional': 'optional',
  'common.backToProjects': 'Back to Frontend Tested Projects', 'common.backToRuns': 'Back to the runs',

  // layout
  'layout.brand': 'Frontend Tests', 'layout.backToDashboard': 'Dashboard', 'layout.theme': 'Toggle theme',
  'layout.demo': 'Demo data: the Frontend Tests back end is not connected (VITE_FRONTEND_TESTS_MOCK).',

  // projects list
  'projects.title': 'Frontend Tested Projects', 'projects.subtitle': 'Projects that have at least one frontend run',
  'projects.newRun': 'New test run',
  'projects.col.project': 'Project', 'projects.col.runs': 'Runs', 'projects.col.status': 'Latest status', 'projects.col.target': 'Last target',
  'projects.empty.title': 'No frontend tests yet', 'projects.empty.text': 'Run your first UI check on a public website. Projects appear here after their first run.',
  'projects.empty.cta': 'Start your first test',

  // runs list
  'runs.title': 'Runs for {name}', 'runs.newRun': 'New run', 'runs.filter': 'Status:', 'runs.emptyFiltered': 'No runs with this status',
  'runs.empty.title': 'No runs for {name} yet', 'runs.empty.text': 'Run a smoke check, a scenario, or inspect a form.',
  'runs.col.target': 'Target URL', 'runs.col.mode': 'Mode', 'runs.col.status': 'Status', 'runs.col.created': 'Created',
  'runs.checksPassed': '{r} checks passed', 'runs.stepsPassed': '{r} steps passed', 'runs.forms': '{n} forms',
  'runs.running': 'running...', 'runs.inspecting': 'inspecting...',

  // details
  'details.queued': 'Queued: waiting for a free browser...', 'details.running': 'Running: the page is being tested...',
  'details.expired': 'Screenshots and traces expire after 30 days and are no longer available. Checks and steps are still shown.',
  'details.downloadTrace': 'Download trace.zip', 'details.crawlDepth': 'crawl depth {n}',
  'details.editAndRerun': 'Edit & rerun',
  'counter.pages': 'Pages', 'counter.checks': 'Checks', 'counter.passed': 'Passed', 'counter.failed': 'Failed',
  'counter.steps': 'Steps', 'counter.skipped': 'Skipped', 'counter.forms': 'Forms',
  'report.pages': 'Pages', 'report.all': 'All', 'report.failedCount': '{n} failed', 'report.steps': 'Steps',
  'report.skippedAfterFailure': 'Steps after the first failure are shown as skipped.', 'report.failureShot': 'Failure screenshot',

  // observe
  'observe.forms': 'Discovered forms', 'observe.ai': 'AI values', 'observe.calls': '{n} call(s)', 'observe.noForms': 'No forms were found on this page.',
  'observe.sameOrigin': 'same origin', 'observe.crossOrigin': 'other origin',
  'observe.field': 'Field', 'observe.type': 'Type', 'observe.required': 'Required', 'observe.status': 'Status',
  'observe.skipped': 'skipped', 'observe.willFill': 'will fill', 'observe.suggested': 'Suggested steps',
  'observe.loadHint': 'Load copies the steps into the Scenario builder. Running them is a new run with mode scenario.',
  'observe.load': 'Load into Scenario builder',

  // new run
  'new.title': 'New test run', 'new.crumb': 'New run', 'new.mode': 'Mode',
  'new.modeHint.smoke': 'Opens the home page (and linked pages) and runs 8 checks per page.',
  'new.modeHint.scenario': 'Runs the steps you build, for example a login. A failed step skips the rest.',
  'new.modeHint.observe': 'Inspects one page, finds its forms and suggests editable steps. Nothing is submitted.',
  'new.targetUrl': 'Target URL', 'new.targetUrlHint': 'Public http/https address, port 80 or 443 only',
  'new.projectName': 'Project name (used only to create a project)', 'new.projectNameHint': 'Suggested from the URL; editable',
  'new.autoSuggested': 'AUTO-SUGGESTED', 'new.nameDisabled': 'An existing project is selected',
  'new.existingProject': 'Or use an existing project', 'new.createNew': '-- none: create a new project --', 'new.noProjects': 'No projects yet',
  'new.existingHint': 'Choosing one disables the project name', 'new.useExisting': 'Use the existing project',
  'new.crawlDepth': 'Crawl depth', 'new.crawl0': '0 - home page only', 'new.crawl1': '1 - home page + linked pages',
  'new.viewports': 'Viewports',
  'new.allowSubmit': 'Allow submit', 'new.allowSubmitWarn': 'Submitting can create real data on the target (accounts, emails, orders). At most one submit per run.',
  'ai.title': 'Suggest steps with AI', 'ai.hint': 'Describe what the test should do. The AI only drafts steps (nothing is executed): review and edit them before you run. Uses your AI quota.',
  'ai.goalPlaceholder': 'e.g. Log in with the test account and check that the dashboard opens', 'ai.button': 'Suggest steps', 'ai.needOwnership': 'Confirm ownership below first.',
  'ai.added': '{n} steps were added to the builder below.', 'ai.empty': 'The AI returned no steps. Try a more specific goal.',
  'new.aiValues': 'Suggest values with AI', 'new.aiValuesHint': 'Text-only AI, limited calls per run; falls back to rule-based values.',
  'new.ownership': 'I own this site or am allowed to test it', 'new.start': 'Start run', 'new.startObserve': 'Inspect page',
  'new.rateLimited': 'Too many runs. You can start again in {n} s.',

  // scenario builder
  'builder.steps': 'Steps', 'builder.addStep': 'Add step', 'builder.noSteps': 'No steps yet. Add the first step.',
  'builder.action': 'Action', 'builder.moveUp': 'Move up', 'builder.moveDown': 'Move down',
  'builder.url': 'URL (path or same site)', 'builder.targetType': 'Target type', 'builder.targetValue': 'Target value', 'builder.targetName': 'Accessible name',
  'builder.value': 'Value', 'builder.useSecret': 'Value from', 'builder.plainText': 'plain text', 'builder.checked': 'Checked',
  'builder.key': 'Key', 'builder.state': 'State', 'builder.timeout': 'Timeout (ms)', 'builder.text': 'Expected text', 'builder.contains': 'URL contains', 'builder.shotName': 'Screenshot name',
  'builder.passwordWarn': 'This looks like a password field filled with plain text. Use a secret instead.',
  'builder.secrets': 'Secrets', 'builder.addSecret': 'Add secret', 'builder.secretName': 'Secret name', 'builder.secretValue': 'Secret value',
  'builder.secretsHint': 'Use a secret in a step value as ${secret:NAME}. Sent once with the run, stored encrypted with a time limit, never shown again.',
  'builder.secretUnused': 'No step uses {name}. Remove it or pick it in a step value.',

  // validation (browser side)
  'val.url.required': 'Enter the website address.', 'val.url.too_long': 'The address is too long (max 2048 characters).',
  'val.url.invalid': 'This is not a valid address. Start with http:// or https://.', 'val.url.scheme': 'Only http and https addresses are supported.',
  'val.url.credentials': 'Remove the user name and password from the address.', 'val.url.port': 'Only port 80 or 443 is allowed.',
  'val.url.private': 'Public website on port 80 or 443 only: localhost and private addresses are not supported.',
  'val.name.required': 'Enter a project name, or pick an existing project.', 'val.name.long': 'The project name is too long.',
  'val.name.duplicate': 'A project with this name already exists.',
  'val.viewports': 'Choose at least one viewport.', 'val.steps.count': 'A scenario needs between 1 and 30 steps.',
  'val.secret.name': 'Secret name: UPPER_CASE letters, digits and _ only, starting with a letter (e.g. LOGIN_PASSWORD).', 'val.secret.duplicate': 'Two secrets have the same name.',
  'val.secret.value': 'Enter the secret value.', 'val.secret.unused': 'Remove the secrets no step uses: {names}.',
  'val.fixErrors': 'Fix the marked fields first.',
  'step.err.url_required': 'Enter a URL.', 'step.err.url_origin': 'Use a path such as /login or an address on the same site.',
  'step.err.target_required': 'Enter the target value.', 'step.err.value_required': 'Enter a value or pick a secret.',
  'step.err.secret_unknown': 'This secret is not in the Secrets list.', 'step.err.key_required': 'Enter a key, for example Enter.',
  'step.err.contains_required': 'Enter the text the URL should contain.', 'step.err.text_required': 'Enter the expected text.',
  'step.err.timeout_invalid': 'The timeout must be a positive number.', 'step.err.screenshot_name': 'Use letters, digits, _ and - only.',

  // states and errors
  'state.forbidden.title': 'No access to this project', 'state.forbidden.text': 'You do not own this project.',
  'state.notFound.title': 'Not found', 'state.notFound.text': 'This project or run does not exist (any more).',
  'err.validation_error': 'Some fields are not valid. Check the marked fields.',
  'err.target_not_allowed': 'Public website on port 80 or 443 only: localhost and private addresses are not supported.',
  'err.unauthorized': 'Your session has expired. Sign in again; the form is kept.',
  'err.forbidden': 'You do not have access to this project.', 'err.not_found': 'Not found.',
  'err.artifacts_expired': 'Artifacts expire after 30 days.',
  'err.rate_limited': 'Too many runs. Wait a moment before starting another one.',
  'err.service_unavailable': 'Service temporarily unavailable.', 'err.network': 'Network error. Check your connection.',
  'err.unknown': 'Something went wrong.',

  // values from the back end
  'status.queued': 'Queued', 'status.running': 'Running', 'status.completed': 'Completed', 'status.completed_with_issues': 'Completed with issues',
  'status.failed': 'Failed', 'status.environment_error': 'Environment error', 'status.passed': 'Passed', 'status.skipped': 'Skipped',
  'mode.smoke': 'smoke', 'mode.scenario': 'scenario', 'mode.observe': 'observe',
  'viewport.desktop': 'Desktop', 'viewport.mobile': 'Mobile',
  'action.goto': 'goto', 'action.click': 'click', 'action.fill': 'fill', 'action.select': 'select', 'action.check': 'check', 'action.press': 'press',
  'action.wait_for': 'wait for', 'action.expect_visible': 'expect visible', 'action.expect_text': 'expect text', 'action.expect_url': 'expect URL', 'action.screenshot': 'screenshot',
  'check.page_loads': 'Page loads', 'check.not_blank': 'Not blank', 'check.title_present': 'Title present', 'check.no_js_errors': 'No JavaScript errors',
  'check.no_failed_requests': 'No failed requests', 'check.no_broken_images': 'No broken images', 'check.no_horizontal_overflow': 'No horizontal overflow', 'check.broken_links': 'No broken links',
  'ai.done': 'done', 'ai.fallback_heuristics': 'rule-based fallback', 'ai.skipped_budget': 'skipped (budget)', 'ai.not_requested': 'not requested',
  'skip.password': 'password', 'skip.payment': 'payment', 'skip.file': 'file', 'skip.captcha': 'CAPTCHA',
};

const ar: Record<string, string> = {
  'common.loading': 'جارٍ التحميل...', 'common.retry': 'إعادة المحاولة', 'common.dismiss': 'إخفاء', 'common.close': 'إغلاق',
  'common.cancel': 'إلغاء', 'common.remove': 'حذف', 'common.viewDetails': 'عرض التفاصيل', 'common.loadMore': 'عرض المزيد',
  'common.yes': 'نعم', 'common.no': 'لا', 'common.optional': 'اختياري',
  'common.backToProjects': 'العودة إلى المشاريع المُختبَرة', 'common.backToRuns': 'العودة إلى التشغيلات',

  'layout.brand': 'اختبار الواجهة', 'layout.backToDashboard': 'لوحة التحكم', 'layout.theme': 'تبديل المظهر',
  'layout.demo': 'بيانات تجريبية: لم يتم ربط الباك الخاص باختبار الواجهة (VITE_FRONTEND_TESTS_MOCK).',

  'projects.title': 'المشاريع المُختبَرة (الواجهة)', 'projects.subtitle': 'المشاريع التي لها تشغيل واحد على الأقل',
  'projects.newRun': 'تشغيل اختبار جديد',
  'projects.col.project': 'المشروع', 'projects.col.runs': 'التشغيلات', 'projects.col.status': 'آخر حالة', 'projects.col.target': 'آخر رابط',
  'projects.empty.title': 'لا توجد اختبارات واجهة بعد', 'projects.empty.text': 'شغّل أول فحص للواجهة على موقع عام. تظهر المشاريع هنا بعد أول تشغيل.',
  'projects.empty.cta': 'ابدأ أول اختبار',

  'runs.title': 'تشغيلات {name}', 'runs.newRun': 'تشغيل جديد', 'runs.filter': 'الحالة:', 'runs.emptyFiltered': 'لا توجد تشغيلات بهذه الحالة',
  'runs.empty.title': 'لا توجد تشغيلات لـ {name} بعد', 'runs.empty.text': 'شغّل فحص smoke أو سيناريو، أو افحص نموذجاً.',
  'runs.col.target': 'الرابط', 'runs.col.mode': 'الوضع', 'runs.col.status': 'الحالة', 'runs.col.created': 'التاريخ',
  'runs.checksPassed': 'نجح {r} فحص', 'runs.stepsPassed': 'نجحت {r} خطوة', 'runs.forms': '{n} نموذج',
  'runs.running': 'قيد التشغيل...', 'runs.inspecting': 'جارٍ الفحص...',

  'details.queued': 'في الانتظار: بانتظار متصفح متاح...', 'details.running': 'قيد التشغيل: جارٍ اختبار الصفحة...',
  'details.expired': 'لقطات الشاشة وملفات trace تنتهي بعد 30 يوماً ولم تعد متاحة. ما زالت الفحوصات والخطوات ظاهرة.',
  'details.downloadTrace': 'تنزيل trace.zip', 'details.crawlDepth': 'عمق الزحف {n}',
  'details.editAndRerun': 'تعديل وإعادة التشغيل',
  'counter.pages': 'الصفحات', 'counter.checks': 'الفحوصات', 'counter.passed': 'نجح', 'counter.failed': 'فشل',
  'counter.steps': 'الخطوات', 'counter.skipped': 'تم تخطيها', 'counter.forms': 'النماذج',
  'report.pages': 'الصفحات', 'report.all': 'الكل', 'report.failedCount': 'فشل {n}', 'report.steps': 'الخطوات',
  'report.skippedAfterFailure': 'الخطوات بعد أول فشل تظهر كمتخطّاة.', 'report.failureShot': 'لقطة شاشة الفشل',

  'observe.forms': 'النماذج المكتشفة', 'observe.ai': 'قيم الذكاء الاصطناعي', 'observe.calls': '{n} استدعاء', 'observe.noForms': 'لم يُعثر على نماذج في هذه الصفحة.',
  'observe.sameOrigin': 'نفس الموقع', 'observe.crossOrigin': 'موقع آخر',
  'observe.field': 'الحقل', 'observe.type': 'النوع', 'observe.required': 'مطلوب', 'observe.status': 'الحالة',
  'observe.skipped': 'تم تخطيه', 'observe.willFill': 'سيُملأ', 'observe.suggested': 'الخطوات المقترحة',
  'observe.loadHint': 'تحميل الخطوات ينسخها إلى بنّاء السيناريو. تشغيلها يتم كتشغيل جديد بوضع scenario.',
  'observe.load': 'تحميل في بنّاء السيناريو',

  'new.title': 'تشغيل اختبار جديد', 'new.crumb': 'تشغيل جديد', 'new.mode': 'الوضع',
  'new.modeHint.smoke': 'يفتح الصفحة الرئيسية (والصفحات المرتبطة) وينفّذ 8 فحوصات لكل صفحة.',
  'new.modeHint.scenario': 'ينفّذ الخطوات التي تبنيها، مثل تسجيل الدخول. فشل خطوة يتخطّى الباقي.',
  'new.modeHint.observe': 'يفحص صفحة واحدة ويكتشف نماذجها ويقترح خطوات قابلة للتعديل. لا يتم إرسال أي شيء.',
  'new.targetUrl': 'رابط الموقع', 'new.targetUrlHint': 'عنوان http/https عام، والمنفذ 80 أو 443 فقط',
  'new.projectName': 'اسم المشروع (يُستخدم لإنشاء مشروع فقط)', 'new.projectNameHint': 'مقترح من الرابط وقابل للتعديل',
  'new.autoSuggested': 'مقترح تلقائياً', 'new.nameDisabled': 'تم اختيار مشروع موجود',
  'new.existingProject': 'أو استخدم مشروعاً موجوداً', 'new.createNew': '-- بدون: إنشاء مشروع جديد --', 'new.noProjects': 'لا توجد مشاريع بعد',
  'new.existingHint': 'اختيار مشروع يعطّل اسم المشروع', 'new.useExisting': 'استخدم المشروع الموجود',
  'new.crawlDepth': 'عمق الزحف', 'new.crawl0': '0 - الصفحة الرئيسية فقط', 'new.crawl1': '1 - الصفحة الرئيسية + الصفحات المرتبطة',
  'new.viewports': 'أحجام الشاشة',
  'new.allowSubmit': 'السماح بالإرسال', 'new.allowSubmitWarn': 'الإرسال قد ينشئ بيانات حقيقية في الموقع (حسابات، رسائل، طلبات). إرسال واحد على الأكثر في كل تشغيل.',
  'ai.title': 'اقتراح خطوات بالذكاء الاصطناعي', 'ai.hint': 'صف ما يجب أن يفعله الاختبار. الذكاء الاصطناعي يقترح خطوات فقط (لا ينفّذ شيئاً): راجعها وعدّلها قبل التشغيل. يستهلك من حصة الذكاء الاصطناعي.',
  'ai.goalPlaceholder': 'مثال: سجّل الدخول بحساب الاختبار وتأكد من فتح لوحة التحكم', 'ai.button': 'اقترح خطوات', 'ai.needOwnership': 'أكّد ملكية الموقع بالأسفل أولاً.',
  'ai.added': 'أُضيفت {n} خطوات إلى المنشئ بالأسفل.', 'ai.empty': 'لم يُرجع الذكاء الاصطناعي أي خطوات. جرّب هدفاً أدق.',
  'new.aiValues': 'اقتراح القيم بالذكاء الاصطناعي', 'new.aiValuesHint': 'نصوص فقط وعدد استدعاءات محدود لكل تشغيل، ويعود لقيم قائمة على القواعد عند الحاجة.',
  'new.ownership': 'أملك هذا الموقع أو مسموح لي باختباره', 'new.start': 'بدء التشغيل', 'new.startObserve': 'فحص الصفحة',
  'new.rateLimited': 'تشغيلات كثيرة. يمكنك البدء من جديد بعد {n} ث.',

  'builder.steps': 'الخطوات', 'builder.addStep': 'إضافة خطوة', 'builder.noSteps': 'لا توجد خطوات بعد. أضف الخطوة الأولى.',
  'builder.action': 'الإجراء', 'builder.moveUp': 'تحريك للأعلى', 'builder.moveDown': 'تحريك للأسفل',
  'builder.url': 'الرابط (مسار أو نفس الموقع)', 'builder.targetType': 'نوع الهدف', 'builder.targetValue': 'قيمة الهدف', 'builder.targetName': 'الاسم المتاح (accessible name)',
  'builder.value': 'القيمة', 'builder.useSecret': 'القيمة من', 'builder.plainText': 'نص عادي', 'builder.checked': 'محدَّد',
  'builder.key': 'المفتاح', 'builder.state': 'الحالة', 'builder.timeout': 'المهلة (ms)', 'builder.text': 'النص المتوقع', 'builder.contains': 'الرابط يحتوي', 'builder.shotName': 'اسم اللقطة',
  'builder.passwordWarn': 'يبدو أنه حقل كلمة مرور مملوء بنص عادي. استخدم سراً (secret) بدلاً منه.',
  'builder.secrets': 'الأسرار', 'builder.addSecret': 'إضافة سر', 'builder.secretName': 'اسم السر', 'builder.secretValue': 'قيمة السر',
  'builder.secretsHint': 'استخدم السر في قيمة الخطوة بالشكل ${secret:NAME}. يُرسل مرة واحدة مع التشغيل، ويُخزَّن مشفراً لمدة محدودة ولا يظهر مرة أخرى.',
  'builder.secretUnused': 'لا توجد خطوة تستخدم {name}. احذفه أو اخترْه في قيمة خطوة.',

  'val.url.required': 'أدخل عنوان الموقع.', 'val.url.too_long': 'العنوان طويل جداً (الحد 2048 حرفاً).',
  'val.url.invalid': 'هذا ليس عنواناً صالحاً. ابدأ بـ http:// أو https://.', 'val.url.scheme': 'يُدعم فقط http و https.',
  'val.url.credentials': 'احذف اسم المستخدم وكلمة المرور من العنوان.', 'val.url.port': 'المنفذ المسموح هو 80 أو 443 فقط.',
  'val.url.private': 'مواقع عامة فقط على المنفذ 80 أو 443: لا يُدعم localhost ولا العناوين الخاصة.',
  'val.name.required': 'أدخل اسم المشروع أو اختر مشروعاً موجوداً.', 'val.name.long': 'اسم المشروع طويل جداً.',
  'val.name.duplicate': 'يوجد مشروع بنفس هذا الاسم.',
  'val.viewports': 'اختر حجم شاشة واحداً على الأقل.', 'val.steps.count': 'السيناريو يحتاج من 1 إلى 30 خطوة.',
  'val.secret.name': 'اسم السر: أحرف إنجليزية كبيرة وأرقام و _ فقط، ويبدأ بحرف (مثل LOGIN_PASSWORD).', 'val.secret.duplicate': 'سرّان لهما نفس الاسم.',
  'val.secret.value': 'أدخل قيمة السر.', 'val.secret.unused': 'احذف الأسرار التي لا تستخدمها أي خطوة: {names}.',
  'val.fixErrors': 'صحّح الحقول المعلَّمة أولاً.',
  'step.err.url_required': 'أدخل رابطاً.', 'step.err.url_origin': 'استخدم مساراً مثل /login أو عنواناً من نفس الموقع.',
  'step.err.target_required': 'أدخل قيمة الهدف.', 'step.err.value_required': 'أدخل قيمة أو اختر سراً.',
  'step.err.secret_unknown': 'هذا السر غير موجود في قائمة الأسرار.', 'step.err.key_required': 'أدخل مفتاحاً، مثل Enter.',
  'step.err.contains_required': 'أدخل النص الذي يجب أن يحتويه الرابط.', 'step.err.text_required': 'أدخل النص المتوقع.',
  'step.err.timeout_invalid': 'المهلة يجب أن تكون رقماً موجباً.', 'step.err.screenshot_name': 'استخدم أحرفاً وأرقاماً و _ و - فقط.',

  'state.forbidden.title': 'لا صلاحية للوصول إلى هذا المشروع', 'state.forbidden.text': 'أنت لا تملك هذا المشروع.',
  'state.notFound.title': 'غير موجود', 'state.notFound.text': 'هذا المشروع أو التشغيل غير موجود (أو لم يعد موجوداً).',
  'err.validation_error': 'بعض الحقول غير صالحة. راجع الحقول المعلَّمة.',
  'err.target_not_allowed': 'مواقع عامة فقط على المنفذ 80 أو 443: لا يُدعم localhost ولا العناوين الخاصة.',
  'err.unauthorized': 'انتهت الجلسة. سجّل الدخول من جديد؛ النموذج محفوظ.',
  'err.forbidden': 'لا تملك صلاحية الوصول إلى هذا المشروع.', 'err.not_found': 'غير موجود.',
  'err.artifacts_expired': 'الملفات تنتهي بعد 30 يوماً.',
  'err.rate_limited': 'تشغيلات كثيرة. انتظر قليلاً قبل بدء تشغيل آخر.',
  'err.service_unavailable': 'الخدمة غير متاحة مؤقتاً.', 'err.network': 'خطأ في الشبكة. تحقق من الاتصال.',
  'err.unknown': 'حدث خطأ ما.',

  'status.queued': 'في الانتظار', 'status.running': 'قيد التشغيل', 'status.completed': 'اكتمل', 'status.completed_with_issues': 'اكتمل مع مشاكل',
  'status.failed': 'فشل', 'status.environment_error': 'خطأ في البيئة', 'status.passed': 'نجح', 'status.skipped': 'تم تخطيه',
  'mode.smoke': 'smoke', 'mode.scenario': 'سيناريو', 'mode.observe': 'مراقبة',
  'viewport.desktop': 'سطح المكتب', 'viewport.mobile': 'الجوال',
  'action.goto': 'انتقال', 'action.click': 'نقر', 'action.fill': 'تعبئة', 'action.select': 'اختيار', 'action.check': 'تحديد', 'action.press': 'ضغط مفتاح',
  'action.wait_for': 'انتظار', 'action.expect_visible': 'توقّع ظهور', 'action.expect_text': 'توقّع نص', 'action.expect_url': 'توقّع الرابط', 'action.screenshot': 'لقطة شاشة',
  'check.page_loads': 'تحميل الصفحة', 'check.not_blank': 'الصفحة غير فارغة', 'check.title_present': 'وجود العنوان', 'check.no_js_errors': 'لا أخطاء JavaScript',
  'check.no_failed_requests': 'لا طلبات فاشلة', 'check.no_broken_images': 'لا صور مكسورة', 'check.no_horizontal_overflow': 'لا تجاوز أفقي', 'check.broken_links': 'لا روابط مكسورة',
  'ai.done': 'تم', 'ai.fallback_heuristics': 'قيم قائمة على القواعد', 'ai.skipped_budget': 'تم التخطي (الحد)', 'ai.not_requested': 'لم يُطلب',
  'skip.password': 'كلمة مرور', 'skip.payment': 'دفع', 'skip.file': 'ملف', 'skip.captcha': 'CAPTCHA',
};

export const frontendTestsDict = { en, ar };

const humanize = (v: string): string => {
  const s = v.replace(/[_-]+/g, ' ').trim();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : v;
};

export function useFtT() {
  const { language } = useLanguage();
  const table = language === 'ar' ? ar : en;

  /** Returns the key itself when it is unknown, so callers can detect a missing translation. */
  const t = useCallback(
    (key: string, params?: Record<string, string | number>): string => {
      let text = table[key] ?? key;
      if (params) for (const [k, v] of Object.entries(params)) text = text.split(`{${k}}`).join(String(v));
      return text;
    },
    [table],
  );

  const label = useCallback(
    (prefix: 'status' | 'mode' | 'viewport' | 'action' | 'check' | 'ai' | 'skip', value: string): string =>
      table[`${prefix}.${value}`] ?? humanize(value),
    [table],
  );

  return { t, label, language, isRTL: language === 'ar' };
}
