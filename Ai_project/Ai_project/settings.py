from pathlib import Path
import os
from datetime import timedelta
from dotenv import load_dotenv  # 👈 أضف هذا السطر

BASE_DIR = Path(__file__).resolve().parent.parent

# Try multiple possible .env locations for different environments
env_paths = [
    os.path.join(BASE_DIR.parent, '.env'),  # Local development
    '/app/.env',  # Docker container
    '.env'  # Current directory
]

for env_path in env_paths:
    if os.path.exists(env_path):
        load_dotenv(env_path)
        break

# قراءة DEBUG أولاً لتحديد البيئة
DEBUG = os.environ.get('DEBUG', 'True') == 'True'

# ===== SECURITY: API Keys and Secret Keys =====
# في التطوير: استخدم قيم افتراضية آمنة
# في الإنتاج: يجب تعيين المتغيرات في .env
if DEBUG:
    # Development environment - use free test key
    OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")  # المفتاح بـ .env بس، مش بالكود
    SERVICE_API_KEY = os.environ.get('AI_SERVICE_KEY', "test-service-key")
    SECRET_KEY = os.environ.get('AI_DJANGO_SECRET_KEY', 'django-insecure-test-key-for-development-only')
else:
    # Production environment - must be set in .env
    OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")
    SERVICE_API_KEY = os.environ.get('AI_SERVICE_KEY')
    SECRET_KEY = os.environ.get('AI_DJANGO_SECRET_KEY')
    
    # Validate that required keys are set
    if not OPENROUTER_API_KEY:
        raise ValueError("❌ OPENROUTER_API_KEY must be set in production environment")
    if not SERVICE_API_KEY:
        raise ValueError("❌ AI_SERVICE_KEY must be set in production environment")
    if not SECRET_KEY:
        raise ValueError("❌ AI_DJANGO_SECRET_KEY must be set in production environment")

# Notification Service URL
NOTIFICATION_SERVICE_URL = os.environ.get('NOTIFICATION_SERVICE_URL', 'http://notification_django:8000') 

# دائماً استخدم ['*'] في التطوير لتجنب مشاكل Host
ALLOWED_HOSTS = ['*', 'ai_django_app:8000', 'localhost', '127.0.0.1'] 
    

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'core_ai',
    'rest_framework',
    'rest_framework_simplejwt',
    'corsheaders',
    'drf_yasg',
    # ملاحظة: إذا كنت تستخدم CELERY_BEAT_SCHEDULER من نوع DatabaseScheduler، 
    # فقد تحتاج إلى إضافة 'django_celery_beat' هنا.
]


MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'Ai_project.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'Ai_project.wsgi.application'



DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3', 
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

MONGO_HOST = os.environ.get('MONGO_HOST', 'localhost')  
MONGO_PORT = int(os.environ.get('MONGO_PORT', 27017))
MONGO_DB_NAME = os.environ.get('MONGO_DB_NAME', 'ai_mongodb_db')


CODE_FILES_COLLECTION = 'code_files'
ANALYSIS_JOBS_COLLECTION = 'analysis_jobs'
ANALYSIS_RESULTS_COLLECTION = 'analysis_results'
AI_EXPLANATIONS_COLLECTION = 'ai_explanations'
AI_TASKS_COLLECTION = 'ai_tasks'
DOCUMENTATION_FILES_COLLECTION = 'documentation_files'
GENERATED_FILES_COLLECTION = 'generated_files'
PROJECT_ANALYSIS_RESULTS_COLLECTION = 'project_analysis_results'

# ── Feature 1: Generate Trusted Tests (core_ai/services/test_generation) ─────────────────────────
TEST_JOBS_COLLECTION = 'test_jobs'
# Test routes check the user's token with the key UPM signs it with.
# Empty key → every test route answers 401.
TESTGEN_JWT_SIGNING_KEY = os.environ.get('UPM_JWT_SIGNING_KEY', '')
# Before a job starts, UPM is asked (with the caller's token) whether the project is theirs.
UPM_INTERNAL_URL = os.environ.get('UPM_INTERNAL_URL', 'http://web:8000')
# Analysis gate: how often a waiting job checks again, and when it gives up.
TESTGEN_GATE_POLL_SECONDS = 5
TESTGEN_GATE_MAX_WAIT_SECONDS = 600
# A job still "queued" after this long was never picked up by the worker → reported as failed.
TESTGEN_QUEUE_TIMEOUT_SECONDS = 120
# S2 — generation
TEST_RECORDS_COLLECTION = 'test_records'
TEST_ATTEMPTS_COLLECTION = 'test_attempts'
# One job may not spend more model requests than this (reused answers do not count).
# S4: generation and repair share this limit.
TESTGEN_MAX_REQUESTS_PER_JOB = 30
# Free models spend part of this on their own reasoning; 2000 cut real answers off mid-file.
TESTGEN_LLM_MAX_TOKENS = 4000
# None = the client's own model order.
TESTGEN_LLM_MODEL = os.getenv("TESTGEN_LLM_MODEL", "").strip() or None
TESTGEN_UNIT_PROMPT = os.getenv("TESTGEN_UNIT_PROMPT", "unit-v4")
TESTGEN_CONTEXT_MODE = os.getenv("TESTGEN_CONTEXT_MODE", "graph")
TESTGEN_EVAL_TAG = os.getenv("TESTGEN_EVAL_TAG", "").strip()
# S3 — isolated run. Only the testgen_sandbox_worker (queue test_sandbox) starts containers.
TEST_RUNS_COLLECTION = 'test_runs'
TESTGEN_SANDBOX_IMAGE = os.environ.get('TESTGEN_SANDBOX_IMAGE', 'autotest-sandbox:py3.10-s4')
TESTGEN_SANDBOX_TIMEOUT_SECONDS = 60          # one record's run (S4: grows with the number of test cases)
TESTGEN_SANDBOX_FINAL_MAX_SECONDS = 300       # the final run: 60 + 15 x ready tests, capped here
TESTGEN_SANDBOX_MEMORY = '512m'
TESTGEN_SANDBOX_PIDS = 128
TESTGEN_SANDBOX_OUTPUT_LIMIT = 20000          # characters of printed output kept per run
# S4 — repair, failure classes, flaky check, snapshot, preflight
TESTGEN_MAX_REPAIR_ATTEMPTS = 2
TESTGEN_REPAIR_OUTPUT_CHARS = 3000
TESTGEN_PER_TEST_TIMEOUT_SECONDS = 30
TESTGEN_FLAKY_RERUNS = 2
TESTGEN_INSTALL_TIMEOUT_SECONDS = 300
TESTGEN_INSTALL_MEMORY = '2g'                 # the 1g /tmp tmpfs counts inside this
TESTGEN_INSTALL_TMPFS = '1g'
TESTGEN_PROBE_TIMEOUT_SECONDS = 60
TESTGEN_PROBE_MEMORY = '1g'
TESTGEN_ENV_LOCK_STALE_SECONDS = 900
TESTGEN_ENV_FAILED_TTL_SECONDS = 3600
TESTGEN_ENV_KEEP_DAYS = 7
TEST_COVERAGE_SNAPSHOTS_COLLECTION = 'test_coverage_snapshots'
TEST_ENVS_COLLECTION = 'test_envs'

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]



LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True



STATIC_URL = '/static/ai/'
STATIC_ROOT= os.path.join(BASE_DIR, 'staticfiles')

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = '/admin/login/'
LOGIN_REDIRECT_URL = '/admin/'

ADMIN_URL = 'admin/'  # مسار admin الداخلي

USE_X_FORWARDED_HOST = True
USE_X_FORWARDED_PORT = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

FORCE_SCRIPT_NAME = None
ADMIN_MEDIA_PREFIX = '/static/ai/admin/'

SESSION_COOKIE_NAME = 'ai_sessionid'
SESSION_COOKIE_AGE = 1209600  # أسبوعين
SESSION_COOKIE_SECURE = False  # False للـ HTTP
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_SAVE_EVERY_REQUEST = True
SESSION_ENGINE = 'django.contrib.sessions.backends.db'

CSRF_COOKIE_NAME = 'ai_csrftoken'
CSRF_COOKIE_SECURE = False  # False للـ HTTP
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = 'Lax'
CSRF_TRUSTED_ORIGINS = [
    'http://localhost',
    'http://127.0.0.1',
    'http://localhost:3000',
    'http://127.0.0.1:3000',
    'http://localhost:3001',
    'http://127.0.0.1:3001',
    'http://localhost:80',
    'http://127.0.0.1:80',
    'http://upm_api_gateway'
]
CSRF_USE_SESSIONS = False
CSRF_COOKIE_AGE = 31449600  # سنة واحدة

CORS_ALLOWED_ORIGINS = [
    "http://localhost",
    "http://localhost:80",
    "http://localhost:3000",
    "http://localhost:3001",
    "http://127.0.0.1",
    "http://127.0.0.1:80",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:3001",
]
CORS_ALLOW_CREDENTIALS = True
CORS_EXPOSE_HEADERS = ["X-Affected-Unavailable"]

REST_FRAMEWORK = {
   'DEFAULT_AUTHENTICATION_CLASSES': (
       'rest_framework_simplejwt.authentication.JWTAuthentication', # إضافة هذا السطر
       'rest_framework.authentication.SessionAuthentication',
        'rest_framework.authentication.BasicAuthentication',
  ),
  'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated', # يمكن تغييرها حسب الحاجة
    ),
}

REDIS_HOST = os.environ.get('REDIS_HOST', 'localhost')  # localhost للتطوير، redis للـ Docker
QUOTA_POLICY_REDIS_URL = os.environ.get("QUOTA_POLICY_REDIS_URL", "redis://localhost:6381/3")
QUOTA_NOTIFICATION_TOKEN = os.environ.get("QUOTA_NOTIFICATION_TOKEN", "")
QUOTA_POLICY_DB = {
    "host": os.environ.get("QUOTA_POLICY_DB_HOST", "localhost"),
    "port": int(os.environ.get("QUOTA_POLICY_DB_PORT", "3307")),
    "database": os.environ.get("QUOTA_POLICY_DB_NAME", "upm_mysql_db"),
    "user": os.environ.get("QUOTA_POLICY_DB_USER", ""),
    "password": os.environ.get("QUOTA_POLICY_DB_PASSWORD", ""),
}
CELERY_BROKER_URL = os.environ.get('CELERY_BROKER_URL', f'redis://{REDIS_HOST}:6379/0')
CELERY_RESULT_BACKEND = os.environ.get('CELERY_RESULT_BACKEND', f'redis://{REDIS_HOST}:6379/0')
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = 'UTC'
CELERY_ENABLE_UTC = True
CELERY_IMPORTS = ("core_ai.celery_tasks.quota_tasks",)
# Test runs go to their own queue, consumed only by testgen_sandbox_worker (the only one with Docker).
CELERY_TASK_ROUTES = {'core_ai.testgen.sandbox_pass': {'queue': 'test_sandbox'}}


CELERY_BEAT_SCHEDULER = 'django_celery_beat.schedulers:DatabaseScheduler'

# ── F6: Frontend UI Testing (Spec 01: API Foundation) ───────────────────────
F6_RATE_LIMIT_RUNS_PER_HOUR = int(os.environ.get('F6_RATE_LIMIT_RUNS_PER_HOUR', '10'))
F6_REDIS_DB = int(os.environ.get('F6_REDIS_DB', '1'))
F6_REDIS_PREFIX = os.environ.get('F6_REDIS_PREFIX', 'f6:')
F6_RUNS_COLLECTION = os.environ.get('F6_RUNS_COLLECTION', 'frontend_runs')
F6_AUDIT_COLLECTION = os.environ.get('F6_AUDIT_COLLECTION', 'frontend_audit')
F6_SECRETS_COLLECTION = os.environ.get('F6_SECRETS_COLLECTION', 'frontend_secrets')
F6_ARTIFACTS_COLLECTION = os.environ.get('F6_ARTIFACTS_COLLECTION', 'frontend_artifacts')

# --- F6 Spec 03: egress proxy ---
F6_EGRESS_PROXY_URL = os.environ.get('F6_EGRESS_PROXY', '')
# ----------------------------------------

# --- F6 Spec 04: executor worker ---
F6_RUNNER_IMAGE = os.environ.get('F6_RUNNER_IMAGE', 'atdg-f6-runner:1')
F6_RUNNER_TIMEOUT_SECONDS = int(os.environ.get('F6_RUNNER_TIMEOUT_SECONDS', '180'))
F6_WORKER_BROKER_URL = os.environ.get('F6_WORKER_BROKER_URL', 'redis://localhost:6379/1')
F6_WORKER_RESULT_BACKEND = os.environ.get('F6_WORKER_RESULT_BACKEND', 'redis://localhost:6379/1')
if isinstance(CELERY_TASK_ROUTES, dict):
    CELERY_TASK_ROUTES.update({'f6.run_smoke': {'queue': 'test_frontend'}})
# ----------------------------------------

# --- F6 Spec 06: hardening (rate limits, sweeper, retention) ---
F6_ACTIVE_RUN_LIMIT = int(os.environ.get('F6_ACTIVE_RUN_LIMIT', '1'))
F6_DAILY_RUN_LIMIT = int(os.environ.get('F6_DAILY_RUN_LIMIT', '20'))
F6_RATE_LIMIT_HOST_RUNS_PER_HOUR = int(os.environ.get('F6_RATE_LIMIT_HOST_RUNS_PER_HOUR', '5'))
F6_STUCK_RUN_MINUTES = int(os.environ.get('F6_STUCK_RUN_MINUTES', '10'))
F6_SWEEP_INTERVAL_SECONDS = int(os.environ.get('F6_SWEEP_INTERVAL_SECONDS', '300'))
F6_ARTIFACT_RETENTION_DAYS = int(os.environ.get('F6_ARTIFACT_RETENTION_DAYS', '30'))
F6_RUN_RETENTION_DAYS = int(os.environ.get('F6_RUN_RETENTION_DAYS', '90'))
F6_RETENTION_INTERVAL_SECONDS = int(os.environ.get('F6_RETENTION_INTERVAL_SECONDS', '86400'))
# F6_RATE_LIMIT_RUNS_PER_HOUR (Spec 01) is superseded by the Spec 06
# contract limits above; kept defined for backward compatibility.
# ------------------------------------------------------------

# --- F6 Spec 07: scenario mode (steps, secrets) ---
F6_SECRETS_KEY = os.environ.get('F6_SECRETS_KEY', '')
F6_SECRETS_TTL_SECONDS = int(os.environ.get('F6_SECRETS_TTL_SECONDS', '3600'))
F6_SCENARIO_MAX_STEPS = int(os.environ.get('F6_SCENARIO_MAX_STEPS', '30'))
F6_SCENARIO_STEP_TIMEOUT_MS = int(os.environ.get('F6_SCENARIO_STEP_TIMEOUT_MS', '10000'))
F6_SECRETS_MAX_PER_RUN = int(os.environ.get('F6_SECRETS_MAX_PER_RUN', '20'))
# ----------------------------------------

# --- F6 Spec 08: AI scenario assist (advisory suggestions only) ---
F6_AI_MODEL = os.environ.get('F6_AI_MODEL', '')
F6_AI_MAX_OUTPUT_TOKENS = int(os.environ.get('F6_AI_MAX_OUTPUT_TOKENS', '3000'))
F6_AI_DAILY_LIMIT = int(os.environ.get('F6_AI_DAILY_LIMIT', '20'))
F6_AI_CONTEXT_MAX_CHARS = int(os.environ.get('F6_AI_CONTEXT_MAX_CHARS', '16000'))
F6_AI_FETCH_TIMEOUT_SECONDS = int(os.environ.get('F6_AI_FETCH_TIMEOUT_SECONDS', '10'))
F6_AI_MAX_CONTEXT_BYTES = int(os.environ.get('F6_AI_MAX_CONTEXT_BYTES', '524288'))
# ------------------------------------------------------------



LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO', # أو DEBUG
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': True,
        },
        'django.request': { # هذا هو المهم لأخطاء 500
            'handlers': ['console'],
            'level': 'ERROR',
            'propagate': False,
        },
        'Ai_project.middleware': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
    }
}
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'llm-cache',
        'TIMEOUT': 3600 * 24,  # 24 ساعة
        'OPTIONS': {
            'MAX_ENTRIES': 1000,
        }
    }
}

LLM_RATE_LIMIT = {
    'MAX_REQUESTS_PER_DAY': 50,  # للحساب المجاني
    'CACHE_TIMEOUT': 3600 * 24,  # 24 ساعة
    'RETRY_AFTER_MINUTES': 60,   # انتظار ساعة بعد rate limit
}


# F4 affected tests (disabled per binding until explicitly enabled).
def _f4_positive_int(name, default):
    value = int(os.environ.get(name, default))
    if value <= 0:
        raise ValueError(f'{name} must be positive')
    return value

F4_AFFECTED_UNIT_PERCENT = _f4_positive_int("F4_AFFECTED_UNIT_PERCENT", 50)
F4_UNRESOLVED_CALL_PERCENT = _f4_positive_int("F4_UNRESOLVED_CALL_PERCENT", 25)
F4_UNRESOLVED_CALL_MINIMUM = _f4_positive_int("F4_UNRESOLVED_CALL_MINIMUM", 3)
F4_ORPHAN_GRACE_SECONDS = _f4_positive_int("F4_ORPHAN_GRACE_SECONDS", 604800)
if max(F4_AFFECTED_UNIT_PERCENT, F4_UNRESOLVED_CALL_PERCENT) > 100:
    raise ValueError("F4 percentage thresholds must be at most 100")
F4_GENERATION_LEVELS = tuple(dict.fromkeys(level.strip() for level in os.environ.get("F4_GENERATION_LEVELS", "unit").split(",") if level.strip()))
if set(F4_GENERATION_LEVELS) - {"unit", "edge", "integration"}:
    raise ValueError("Invalid F4 generation level")
F4_MODEL_REQUEST_LIMIT = int(os.environ.get("F4_MODEL_REQUEST_LIMIT", "0"))
if F4_MODEL_REQUEST_LIMIT < 0:
    raise ValueError("F4 model request limit must be nonnegative")

F4_UPM_CONTROL_KEY = os.environ.get("INTERNAL_SERVICE_KEY", "dev-internal-key-change-in-prod" if DEBUG else "")
F4_CONTROL_TIMEOUT_SECONDS = _f4_positive_int("F4_CONTROL_TIMEOUT_SECONDS", 10)
F4_MAX_SOURCE_REQUEST_BYTES = _f4_positive_int("F4_MAX_SOURCE_REQUEST_BYTES", 32 * 1024 * 1024)
F4_STAGED_PAYLOADS_COLLECTION = "f4_staged_payloads"

# P1A internal fixture. Empty configuration leaves execution disabled.
F4_FIXTURE_PROJECT_ID = os.environ.get("F4_FIXTURE_PROJECT_ID", "")
F4_FIXTURE_RECORD_ID = os.environ.get("F4_FIXTURE_RECORD_ID", "")
CELERY_IMPORTS += ("core_ai.celery_tasks.affected_tasks",)
CELERY_TASK_ROUTES["core_ai.f4.fixture_stage"] = {"queue": "test_sandbox"}

F4_GENERAL_EXECUTION_ENABLED = os.environ.get("F4_GENERAL_EXECUTION_ENABLED", "false").lower() == "true"

F4_GENERATION_ENABLED = os.environ.get("F4_GENERATION_ENABLED", "false").lower() == "true"
