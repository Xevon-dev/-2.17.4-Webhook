import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = "dev-only-not-for-production"
DEBUG = True
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "orders",
    "payments",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        # Під одночасні запити: чекати на блокування до 20 с, а транзакцію одразу
        # брати на запис. Без цього два одночасні webhook-и можуть дати 500
        # «database is locked» замість нормальної відповіді.
        "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"},
    }
}

AUTH_PASSWORD_VALIDATORS = []

LANGUAGE_CODE = "uk"
TIME_ZONE = "Europe/Kyiv"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- PayBuddy ---
# Адреса платіжного сервісу PayBuddy (окремий застосунок на Flask, тека
# paybuddy-service/) і адреса, на яку він має надсилати webhook-и. Другу PayBuddy
# нізвідки не знає — магазин повідомляє її сам під час реєстрації платежу.
PAYBUDDY_API_URL = os.environ.get("PAYBUDDY_API_URL", "http://127.0.0.1:9000")
SHOP_CALLBACK_URL = os.environ.get(
    "SHOP_CALLBACK_URL", "http://127.0.0.1:8000/api/webhooks/payment/"
)
PAYBUDDY_WEBHOOK_SECRET = os.environ.get("PAYBUDDY_WEBHOOK_SECRET", "")
PAYBUDDY_TIMEOUT = float(os.environ.get("PAYBUDDY_TIMEOUT", "5"))
