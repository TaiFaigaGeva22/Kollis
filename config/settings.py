"""
הגדרות מערכת קוליס.

בפיתוח: עובד מיד, בלי הגדרות נוספות (מסד נתונים SQLite בתוך התיקייה).
בענן: כל מה שצריך נקרא ממשתני סביבה — ראו .env.example
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


def env_bool(key: str, default: bool = False) -> bool:
    return env(key, str(default)).lower() in ("1", "true", "yes", "on")


# ---------------------------------------------------------------- אבטחה

# בפיתוח נוצר מפתח קבוע. בענן חובה להגדיר SECRET_KEY אמיתי במשתני סביבה.
SECRET_KEY = env("SECRET_KEY", "dev-only-key-do-not-use-in-production")

DEBUG = env_bool("DEBUG", True)

ALLOWED_HOSTS = [h.strip() for h in env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]

CSRF_TRUSTED_ORIGINS = [
    o.strip() for o in env("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()
]

# Render מספק את הכתובת הציבורית של השירות בעצמו, כך שאין צורך
# להזין אותה ידנית ואי אפשר לשכוח אותה אחרי שינוי שם.
RENDER_HOSTNAME = env("RENDER_EXTERNAL_HOSTNAME")
if RENDER_HOSTNAME:
    if RENDER_HOSTNAME not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(RENDER_HOSTNAME)
    render_origin = f"https://{RENDER_HOSTNAME}"
    if render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(render_origin)

if not DEBUG:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

    # HSTS מורה לדפדפן לגשת לכתובת הזאת רק ב-HTTPS.
    SECURE_HSTS_SECONDS = int(env("SECURE_HSTS_SECONDS", "31536000"))

    # שתי ההגדרות הבאות כבויות בכוונה.
    #
    # includeSubDomains מרחיב את הכפייה לכל תת-הדומיינים, ו-preload רושם
    # את הדומיין ברשימה קבועה בתוך הדפדפנים — צעד שקשה מאוד לבטל.
    # המערכת יושבת על תת-דומיין של חברה שיש לה אתר ומיילים פעילים,
    # ואסור שהגדרה שלנו תשפיע עליהם. להדליק רק במודע.
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
    SECURE_HSTS_PRELOAD = env_bool("SECURE_HSTS_PRELOAD", False)

# סגירת הדפדפן מנתקת מהמערכת. פתיחה מחדש תדרוש סיסמה.
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

# ובנוסף, ניתוק אחרי חוסר פעילות. ארבע שעות ולא פחות, כדי שלא יאבד
# סיכום ארוך שנכתב לאט — כל פעולה במערכת מאפסת את השעון.
SESSION_COOKIE_AGE = int(env("SESSION_HOURS", "4")) * 60 * 60
SESSION_SAVE_EVERY_REQUEST = True

# עוגיית ההתחברות לא נגישה לקוד בדפדפן, ולא נשלחת לאתרים אחרים
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"


# ---------------------------------------------------------------- אפליקציות

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # אפליקציות המערכת
    "apps.core",
    "apps.training",
    "apps.feedback",
    "apps.summaries",
    "apps.certificates",
    "apps.exams",
    "apps.finance",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.AuditActorMiddleware",
    "apps.core.middleware.NoIndexMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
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


# ---------------------------------------------------------------- מסד נתונים

DATABASE_URL = env("DATABASE_URL")

if DATABASE_URL:
    # בענן: Postgres. פורמט postgres://user:pass@host:port/dbname
    from urllib.parse import urlparse

    url = urlparse(DATABASE_URL)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": url.path.lstrip("/"),
            "USER": url.username,
            "PASSWORD": url.password,
            "HOST": url.hostname,
            "PORT": url.port or 5432,
            "CONN_MAX_AGE": 600,
            "OPTIONS": {"sslmode": env("DB_SSLMODE", "require")},
        }
    }
else:
    # בפיתוח: קובץ אחד בתוך התיקייה. לא דורש שום התקנה.
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "kollis.sqlite3",
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "core.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "/admin/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"


# ---------------------------------------------------------------- שפה וזמן

LANGUAGE_CODE = "he"
TIME_ZONE = "Asia/Jerusalem"   # לפי תשובה 8.8 — הכל נרשם לפי שעון ישראל
USE_I18N = True
USE_TZ = True

LANGUAGES = [("he", "עברית")]


# ---------------------------------------------------------------- קבצים

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
        if not DEBUG
        else "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}

# תקרת גודל להעלאת קובץ — 25MB
DATA_UPLOAD_MAX_MEMORY_SIZE = 25 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 25 * 1024 * 1024


# ---------------------------------------------------------------- דואר

# בפיתוח המיילים מודפסים לטרמינל במקום להישלח.
if env("EMAIL_HOST"):
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = env("EMAIL_HOST")
    EMAIL_PORT = int(env("EMAIL_PORT", "587"))
    EMAIL_HOST_USER = env("EMAIL_HOST_USER")
    EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD")
    EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "Kollis <office@example.co.il>")


# ---------------------------------------------------------------- המערכת

# כתובת הבסיס שממנה נבנים הקישורים האישיים שנשלחים למדריכים.
SITE_BASE_URL = env("SITE_BASE_URL", "http://127.0.0.1:8000")

# למי נשלחת התראה כשמדריך מגיש משובים. מופרד בפסיקים.
# ריק = אין התראות. בפיתוח ההודעות נכתבות ליומן ולא נשלחות.
FEEDBACK_NOTIFY_EMAILS = [
    a.strip() for a in env("FEEDBACK_NOTIFY_EMAILS", "").split(",") if a.strip()
]

# תוקף קישור המבחן, בשעות. המבחן נעשה בסוף יום ההדרכה, ואין סיבה
# שהקישור יישאר פתוח אחרי זה. עמוד התוצאות האישי נשאר פתוח תמיד.
EXAM_LINK_VALID_HOURS = int(env("EXAM_LINK_VALID_HOURS", "24"))

# תוקף קישור מילוי משוב, בימים.
FEEDBACK_LINK_VALID_DAYS = int(env("FEEDBACK_LINK_VALID_DAYS", "60"))

COMPANY_NAME = "Kollis Strategic Solutions"
COMPANY_NAME_HE = "קוליס"
