# ملخّص تنفيذ F5 / Q1 — AI Gateway وUsage Ledger

Q1 هي الشريحة الأولى من F5. هالتقرير بيغطّي تغييرات Q1 على **Feature 1**، بما فيها تدفّق الـjob من S1 ومسارات التوليد والإصلاح المبنية عليه.

## شو نفّذنا

- صار عامل Celery يربط النداء بهوية المالك المخزّنة في `job.user_id`. الـfacade بيمرّر رقم الـjob والـrecord، وغرض النداء (`generate` أو `repair`)، ورقم المحاولة المنطقية. طلبات unit وedge وintegration بتستخدم نفس البوابة وبتحتفظ بميزانية الطلبات الموجودة.
- الـGateway بتقدّر عدد توكنات الإدخال وبتحتفظ بالتقدير وسقف الإخراج منفصلين عن الاستهلاك الفعلي. بتستخدم tokenizer الموديل إذا كان متاح، مع تقدير ثابت من حجم الرسالة عند غيابه.
- عميل OpenRouter بيبلّغ الـGateway عند كل محاولة HTTP. محاولة الـfallback إلها سجل خاص وبترتبط بنفس رقم المحاولة المنطقية. حفظنا مسار الـtext القديم مع سلوك الـcache، وقراءة رد من الـcache المحلي ما بتسجّل استهلاك مزوّد.
- مجموعة MongoDB `llm_usage` بتخزّن سجل append-only لكل محاولة. السجل فيه الموديل، الحالة، الوقت، والاستهلاك المبلّغ عنه. توكنات الكاش جزء من إجمالي الإدخال، و`null` بيعني إنّ القيمة مفقودة. الفهرس غير الفريد على `job_id` بيدعم استعلامات المطابقة.
- فشل MongoDB بيطلع كـ`ERROR` قابل للربط بالمالك والـjob والـrecord، مع الحفاظ على نتيجة OpenRouter ودون إعادة النداء.
- مرّرنا مستدعي توليد التوثيق وتحليل التعارض وتقييم الشروحات وفحص الموديل عبر الـGateway. قرار التنفيذ للمسارات القديمة اللي ما عندها هوية مستخدم موثّقة هو تسجيلها تحت معرّف خدمة مثل `service:documentation` و`service:conflict_detection`. نسب الاستهلاك لمستخدم محدّد بهالمسارات بيحتاج تمرير هويته من مدخل موثّق. سكربت تقييم التعارض المستقل بمسار `evaluation_conflict.py` خارج تدفّق التطبيق.
- Q1 هي محاسبة داخلية. فرض الحصص، Redis، وسياسات الأدمن جزء من Q2. عرض الاستهلاك والإشعارات ضمن Q3.

## ملفات الكود الجديدة

المسارات التالية نسبةً إلى جذر المشروع.

| الملف | دوره |
| --- | --- |
| `Ai_project/core_ai/ai_engine/errors.py` | تعريف `QuotaExceeded` و`ModelUnavailable` و`GatewayUnavailable`. |
| `Ai_project/core_ai/ai_engine/estimation.py` | تقدير توكنات الرسائل واختيار مسار التقدير الاحتياطي. |
| `Ai_project/core_ai/ai_engine/gateway.py` | نقطة الدخول المشتركة، تمرير بيانات الاستهلاك، وتسجيل نتائج المحاولات. |
| `Ai_project/core_ai/ai_engine/ledger.py` | كتابة `llm_usage`، إنشاء فهرس `job_id`، الاستعلام حسب الـjob، وتسجيل أخطاء MongoDB. |
| `Ai_project/core_ai/tests/test_generation/test_quota_gateway.py` | تغطية التوليد والإصلاح عبر الـfacade، fallback، ربط الهوية، الاستهلاك، الكاش، وفشل كتابة السجل. |

## ملفات الكود المعدّلة

| الملف | شو تغيّر |
| --- | --- |
| `Ai_project/core_ai/ai_engine/llm_client.py` | إضافة مراقبة لكل محاولة OpenRouter، دعم تمرير قائمة الرسائل، وربط فحص الموديل بالبوابة. |
| `Ai_project/core_ai/services/test_generation/llm_facade.py` | ربط عميل Feature 1 الفعلي بالبوابة، تمرير بيانات المحاولة، وإعادة استخدام تعريف الخطأ المشترك. |
| `Ai_project/core_ai/celery_tasks/testgen_tasks.py` | تمرير `user_id` من الـjob المخزّن لربط النداءات بالمالك. |
| `Ai_project/core_ai/ai_engine/agents.py` | ربط طلبات وكلاء التوثيق بالبوابة. |
| `Ai_project/core_ai/services/conflict_detection/behavior_analyzer.py` | ربط تحليل السلوك بالبوابة وتسجيل رقم المحاولة المنطقية. |
| `Ai_project/core_ai/services/conflict_detection/doc_semantic_analyzer.py` | ربط المقارنة الدلالية بين الكود والتوثيق بالبوابة. |
| `Ai_project/core_ai/services/conflict_detection/semantic_analyzer.py` | ربط المقارنة الدلالية بين نسخ الكود بالبوابة. |
| `Ai_project/core_ai/services/evaluation_prompt/llm_judge_exp.py` | ربط تقييم شرح التوثيق بالبوابة. |
| `Ai_project/core_ai/tests/test_generation/test_boundaries.py` | السماح للـfacade باستخدام وحدات Q1 المشتركة، مع إبقاء منع الاستيراد المباشر لعميل المزوّد من Feature 1. |
| `Ai_project/core_ai/tests/test_generation/conftest.py` | تثبيت `graph` و`unit-v4` لكل اختبار Feature 1 حتى ما تتأثر النتائج بإعدادات خارجية. |
| `Ai_project/core_ai/tests/test_behavior_analyzer.py` | تحديث نقطة محاكاة المزوّد بعد نقل الاستدعاء للبوابة. |
| `Ai_project/core_ai/tests/test_doc_semantic_analyzer.py` | تحديث نقطة محاكاة المزوّد بعد نقل الاستدعاء للبوابة. |

ملفات المواصفة المرافقة هي [spec.md](spec.md)، [plan.md](plan.md)، [tasks.md](tasks.md)، و[data-model.md](data-model.md). تفاصيل معايير القبول وأمر إعادة التشغيل موجودة بـ[أدلة T15](t15-evidence.md).

## نتائج التحقق

- نجح **96 اختبار مركّز** للـGateway وعميل OpenRouter وحدود Feature 1 والسجلات ومسار S4 وتحليل code-vs-doc. اختبار الـprovider spy تحقّق من نداء توليد ونداء إصلاح عبر الـfacade باستخدام HTTP مُحاكى.
- تعذّر تشغيل مجموعة Feature 1 مباشرة على Windows بسبب اعتماديات PDF الأصلية `libgobject` وCairo. اختبارا الـhash والـcallees كانا عم يشتغلوا بإعداد `plain` من البيئة، بينما توقعاتهم حسب `graph`. بعد ضبط `TESTGEN_CONTEXT_MODE=graph` و`TESTGEN_UNIT_PROMPT=unit-v4` نجحا. مرّ كامل مجلد اختبارات Feature 1 مع اختبارات عميل OpenRouter وتحليل code-vs-doc بإجمالي **586 اختبار ناجح**. للتشغيل على Windows عطّلنا استيراد محركَي PDF الاختياريين واختصرنا معرّفات حالات JUnit الطويلة داخل عملية الاختبار فقط.
- **Q1 مكتملة.** التشغيل النهائي داخل حاوية AI على Linux أعطى **605 ناجح وصفر فشل**. النتيجة تشمل اختبارات تحليل السلوك الـ19، بما فيها الـ14 اللي ما قدروا يهيّئوا Tree-sitter على Windows. رقم 662 هو مرجع الوثيقة، ونطاق التشغيل الفعلي وأمره موجودان في أدلة T15.
- تحققنا كمان بنداءات فعلية إلى OpenRouter وبقاعدة MongoDB منفصلة اسمها `q1_verification`. أول محاولة رجعت `404` من النموذج المجاني الأول بالقائمة، وانحفظ سجل `provider_error` وظهر فهرس `job_id`. نداء اختبار تاني عبر `openrouter/free` نجح. استعلام الـjob أعاد سجل `ok` واحد وطابق استهلاك المزوّد **24 input tokens و56 output tokens**. معرّف تحقق المطابقة `q1-smoke-efb74bfca59944aab59958a13c3278f6`.
