"""
Django settings for service_desk project.

Настройки читаются из переменных окружения, чтобы один и тот же код
работал и локально (SQLite, консольная почта), и в Docker/продакшене
(PostgreSQL, SMTP). Подробно — в README.md.
"""
import os
from pathlib import Path

from django.urls import reverse_lazy

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
# Для продакшена задайте переменную окружения DJANGO_SECRET_KEY.
SECRET_KEY = os.environ.get(
    'DJANGO_SECRET_KEY',
    'django-insecure-5d^#_m#w=ek90e8w^_@^v^5s=6w$&!evx5eb4^!65)(4c6vd=o'
)

# SECURITY WARNING: don't run with debug turned on in production!
# По умолчанию режим отладки включён; чтобы выключить — DJANGO_DEBUG=0.
DEBUG = os.environ.get('DJANGO_DEBUG', '1') == '1'

# HOSTS через запятую: DJANGO_ALLOWED_HOSTS=example.com,www.example.com
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get('DJANGO_ALLOWED_HOSTS', '').split(',')
    if host.strip()
]

# Доверенные источники (origin) для CSRF в продакшене (через запятую).
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get('DJANGO_CSRF_TRUSTED_ORIGINS', '').split(',')
    if origin.strip()
]


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'rest_framework',
    'simple_history',
    'engine',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'simple_history.middleware.HistoryRequestMiddleware',
]

ROOT_URLCONF = 'service_desk.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates']
        ,
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'engine.context_processors.notification_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'service_desk.wsgi.application'


# Database
# https://docs.djangoproject.com/en/5.2/ref/settings/#databases
#
# По умолчанию SQLite. Для PostgreSQL задайте DB_ENGINE=postgres
# и при необходимости DB_NAME / DB_USER / DB_PASSWORD / DB_HOST / DB_PORT.

if os.environ.get('DB_ENGINE', 'sqlite') == 'postgres':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('DB_NAME', 'servicedesk'),
            'USER': os.environ.get('DB_USER', 'servicedesk'),
            'PASSWORD': os.environ.get('DB_PASSWORD', 'servicedesk'),
            'HOST': os.environ.get('DB_HOST', 'db'),
            'PORT': os.environ.get('DB_PORT', '5432'),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }


# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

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

# Куда перенаправлять после выхода из системы.
# В Django 5.x LogoutView без этого редиректит на сам себя и рендерит
# шаблон registration/logged_out.html.
LOGOUT_REDIRECT_URL = '/'

# Куда вести после успешного входа, если не передан next.
# По умолчанию Django предлагает '/accounts/profile/', которого в проекте нет.
LOGIN_REDIRECT_URL = reverse_lazy('ticket_list_open_url')


# Internationalization
# https://docs.djangoproject.com/en/5.2/topics/i18n/

LANGUAGE_CODE = 'ru'

TIME_ZONE = 'UTC'

USE_I18N = True

USE_TZ = True


# Static and media files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = '/static/'

STATICFILES_DIRS = [
    os.path.join(BASE_DIR, 'static')
]

# Куда collectstatic складывает файлы (нужно для Docker/продакшена).
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Вложения к тикетам (скриншоты и т.п.).
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Максимальный размер одного вложения, МБ.
ATTACHMENT_MAX_SIZE_MB = int(os.environ.get('ATTACHMENT_MAX_SIZE_MB', '10'))

# Email
# https://docs.djangoproject.com/en/5.2/topics/email/
#
# По умолчанию письма пишутся в консоль (удобно в разработке).
# Для SMTP задайте DJANGO_EMAIL_BACKEND=smtp и EMAIL_HOST и т.д.
EMAIL_BACKEND = os.environ.get(
    'DJANGO_EMAIL_BACKEND',
    'django.core.mail.backends.console.EmailBackend',
)
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', '1') == '1'
DEFAULT_FROM_EMAIL = os.environ.get(
    'DEFAULT_FROM_EMAIL', 'Service Desk <no-reply@servicedesk.local>')

# IMAP для команды import_emails (заявки из почты).
EMAIL_IMAP_HOST = os.environ.get('EMAIL_IMAP_HOST', '')
EMAIL_IMAP_USER = os.environ.get('EMAIL_IMAP_USER', '')
EMAIL_IMAP_PASSWORD = os.environ.get('EMAIL_IMAP_PASSWORD', '')

# DRF
REST_FRAMEWORK = {
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
    'DEFAULT_FILTER_BACKENDS': [
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ],
}

# Rate limiting форм входа: не более N попыток за M минут с одного IP.
LOGIN_RATELIMIT_COUNT = int(os.environ.get('LOGIN_RATELIMIT_COUNT', '10'))
LOGIN_RATELIMIT_WINDOW_MINUTES = int(
    os.environ.get('LOGIN_RATELIMIT_WINDOW_MINUTES', '1'))

# SLA: за сколько часов тикет должен быть решён, в зависимости от приоритета.
SLA_HOURS_BY_PRIORITY = {
    1: 4,    # Критический
    2: 8,    # Высокий
    3: 24,   # Нормальный
    4: 72,   # Низкий
    5: 168,  # Очень низкий (неделя)
}

# Telegram-уведомления (необязательно). Если токен не задан — отключено.
# Токен получает у @BotFather, chat ID поддержки — у бота или @userinfobot.
TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN', '')
TELEGRAM_SUPPORT_CHAT_ID = os.environ.get('TELEGRAM_SUPPORT_CHAT_ID', '')

# Базовый URL сайта для абсолютных ссылок в уведомлениях,
# например https://desk.example.com. Пусто — относительные ссылки.
SITE_BASE_URL = os.environ.get('SITE_BASE_URL', '')

# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
