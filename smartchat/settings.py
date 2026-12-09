import os
import json
from pathlib import Path
from decouple import config
import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent

# --------------------------------------------------
# SECURITY
# --------------------------------------------------
SECRET_KEY = config('SECRET_KEY')
DEBUG = config('DEBUG', default=False, cast=bool)

if DEBUG:
    # In development, allow common local hostnames (extra hosts via ALLOWED_HOSTS env)
    ALLOWED_HOSTS = config(
        'ALLOWED_HOSTS',
        default='localhost,127.0.0.1,[::1],testserver',
        cast=lambda v: [s.strip() for s in v.split(',') if s.strip()],
    )
else:
    # In production, require explicit configuration (no wildcard)
    ALLOWED_HOSTS = config(
        'ALLOWED_HOSTS',
        cast=lambda v: [s.strip() for s in v.split(',')]
    )

# --------------------------------------------------
# APPLICATIONS
# --------------------------------------------------
INSTALLED_APPS = [
    'daphne',                          # Must be first for ASGI
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Third-party
    'channels',
    # Local apps
    'accounts',
    'chat',
    'scheduler',
    'ai_assist',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',   # serves /static/ in production
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'smartchat.urls'

# --------------------------------------------------
# TEMPLATES
# --------------------------------------------------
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

# --------------------------------------------------
# ASGI / WSGI
# --------------------------------------------------
WSGI_APPLICATION = 'smartchat.wsgi.application'
ASGI_APPLICATION = 'smartchat.asgi.application'

# --------------------------------------------------
# CACHING & SESSIONS (Redis Powered)
# --------------------------------------------------
REDIS_URL = config('REDIS_URL', default=None)

# WebRTC needs a TURN relay in production for callers behind strict NATs.
# Supply a JSON array, e.g. [{"urls":"turn:turn.example.com:3478","username":"...","credential":"..."}].
try:
    _webrtc_ice_servers_raw = config(
        'WEBRTC_ICE_SERVERS', default='[{"urls":"stun:stun.l.google.com:19302"}]').strip()
    # python-decouple may preserve outer single quotes in .env values. Accept
    # either quoted or bare JSON while keeping the JSON itself strict.
    if (len(_webrtc_ice_servers_raw) >= 2
            and _webrtc_ice_servers_raw[0] == _webrtc_ice_servers_raw[-1]
            and _webrtc_ice_servers_raw[0] in "'\""):
        _webrtc_ice_servers_raw = _webrtc_ice_servers_raw[1:-1]
    WEBRTC_ICE_SERVERS = json.loads(_webrtc_ice_servers_raw)
except json.JSONDecodeError as exc:
    raise RuntimeError('WEBRTC_ICE_SERVERS must be valid JSON.') from exc
if not isinstance(WEBRTC_ICE_SERVERS, list) or not all(isinstance(item, dict) for item in WEBRTC_ICE_SERVERS):
    raise RuntimeError('WEBRTC_ICE_SERVERS must be a JSON list of ICE-server objects.')
GROUP_CALL_MAX_PARTICIPANTS = config('GROUP_CALL_MAX_PARTICIPANTS', default=6, cast=int)
if GROUP_CALL_MAX_PARTICIPANTS < 2:
    raise RuntimeError('GROUP_CALL_MAX_PARTICIPANTS must be at least 2.')

if REDIS_URL:
    CACHES = {
        'default': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': REDIS_URL,
            'OPTIONS': {
                'CLIENT_CLASS': 'django_redis.client.DefaultClient',
            }
        }
    }
    # NOTE: SESSION_ENGINE is chosen once, in the SESSION section below.

    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels_redis.core.RedisChannelLayer',
            'CONFIG': {
                "hosts": [REDIS_URL],
            },
        },
    }
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        }
    }
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels.layers.InMemoryChannelLayer',
        },
    }

# --------------------------------------------------
# DATABASE — PostgreSQL
# --------------------------------------------------
DATABASES = {
    'default': dj_database_url.parse(
        config('DATABASE_URL'),
        conn_max_age=60,
        conn_health_checks=True,
    ),
}

# --------------------------------------------------
# CUSTOM USER MODEL
# --------------------------------------------------
AUTH_USER_MODEL = 'accounts.User'

# --------------------------------------------------
# AUTHENTICATION BACKENDS
# --------------------------------------------------
AUTHENTICATION_BACKENDS = [
    'accounts.backends.EmailBackend',
    'django.contrib.auth.backends.ModelBackend',
]

# --------------------------------------------------
# PASSWORD VALIDATION
# --------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# --------------------------------------------------
# INTERNATIONALIZATION
# --------------------------------------------------
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True

# --------------------------------------------------
# STATIC FILES
# --------------------------------------------------
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

# --------------------------------------------------
# MEDIA FILES
# --------------------------------------------------
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# --------------------------------------------------
# DEFAULT PRIMARY KEY
# --------------------------------------------------
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# --------------------------------------------------
# EMAIL CONFIGURATION
# --------------------------------------------------
if DEBUG:
    # Use console backend for development if SMTP is not configured
    EMAIL_BACKEND = config('EMAIL_BACKEND', default='django.core.mail.backends.console.EmailBackend')
else:
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'

EMAIL_HOST = config('EMAIL_HOST', default='smtp.gmail.com')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='SmartChat <noreply@smartchat.local>')

# --------------------------------------------------
# SESSION
# --------------------------------------------------
# Redis available -> write-through cache in front of the DB (fast, but survives a Redis flush).
SESSION_ENGINE = (
    'django.contrib.sessions.backends.cached_db' if REDIS_URL
    else 'django.contrib.sessions.backends.db'
)
SESSION_COOKIE_AGE = 86400          # 1 day
SESSION_SAVE_EVERY_REQUEST = False   # True forced a DB write on every request (incl. each AJAX call)
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_HTTPONLY = True

# --------------------------------------------------
# SECURITY HEADERS (activated in production)
# --------------------------------------------------
if not DEBUG:
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = 'same-origin'
    SECURE_HSTS_SECONDS = 31536000       # 1 year
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    CSRF_COOKIE_HTTPONLY = True
    X_FRAME_OPTIONS = 'DENY'
    # Behind a TLS-terminating proxy (nginx / ALB) Django must trust X-Forwarded-Proto,
    # otherwise SECURE_SSL_REDIRECT loops forever.
    if config('BEHIND_PROXY', default=True, cast=bool):
        SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

CSRF_TRUSTED_ORIGINS = config(
    'CSRF_TRUSTED_ORIGINS', default='',
    cast=lambda v: [s.strip() for s in v.split(',') if s.strip()],
)

# --------------------------------------------------
# UPLOAD LIMITS  (view enforces 10 MB per file; these cap what Django will buffer)
# --------------------------------------------------
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024

# --------------------------------------------------
# OTP SETTINGS
# --------------------------------------------------
OTP_EXPIRY_SECONDS = 300            # 5 minutes
OTP_MAX_ATTEMPTS = 5                # wrong guesses allowed per OTP (tracked in DB, not the session)
OTP_EMAIL_ASYNC = True              # send mail in a background thread
LOGIN_RATE_LIMIT = 10               # login attempts / window / (ip, email)
LOGIN_RATE_WINDOW = 15 * 60

# --------------------------------------------------
# GEMINI API
# --------------------------------------------------
GEMINI_API_KEY = config('GEMINI_API_KEY', default='')
GEMINI_MODEL = config('GEMINI_MODEL', default='gemini-2.5-flash')
AI_RATE_LIMIT = 20                  # AI requests per user per minute

# --------------------------------------------------
# SCHEDULER  (in-process APScheduler; safe to run on several instances)
# --------------------------------------------------
SCHEDULER_ENABLED = config('SCHEDULER_ENABLED', default=True, cast=bool)

# --------------------------------------------------
# LOGIN / LOGOUT REDIRECTS
# --------------------------------------------------
LOGIN_URL = '/accounts/login/'
LOGIN_REDIRECT_URL = '/chat/'
LOGOUT_REDIRECT_URL = '/accounts/login/'

# --------------------------------------------------
# LOGGING
# --------------------------------------------------
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'std': {'format': '%(asctime)s %(levelname)s %(name)s: %(message)s'},
    },
    'handlers': {
        'console': {'class': 'logging.StreamHandler', 'formatter': 'std'},
    },
    'root': {'handlers': ['console'], 'level': config('LOG_LEVEL', default='INFO')},
}
