# מערכת קוליס — תמונת ייצור
#
# הבסיס הוא התמונה הרשמית של Playwright, שכבר מכילה את Chromium ואת כל
# ספריות המערכת שהוא דורש. זה הפתרון האמין להפקת ה-PDF: התקנה ידנית של
# הדפדפן על שרת רגיל נוטה להיכשל בגלל ספריות חסרות.

FROM mcr.microsoft.com/playwright/python:v1.62.0-noble

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DEBUG=False

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt gunicorn==23.0.0 "psycopg[binary]==3.2.3"

COPY . .

# איסוף קבצי העיצוב. רץ עם DEBUG=False כדי שייווצר המניפסט
# שהשרת מצפה לו בזמן ריצה.
RUN python manage.py collectstatic --noinput

# בכל עלייה: מיגרציות, טעינת מאגר הקריטריונים, ויצירת המשתמש הראשון
# אם הוגדרו לכך משתני סביבה. שלוש הפקודות בטוחות להרצה חוזרת ולא
# דורסות מידע קיים. ואז השרת.
#
# עובד יחיד עם ארבעה חוטים — צריכת זיכרון נמוכה, ומספיק בהחלט
# לחמישה משתמשים. Chromium נטען רק כשמפיקים PDF.
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py seed_kollis && python manage.py backfill_criteria && python manage.py seed_exam_questions && python manage.py backfill_exam_questions && python manage.py seed_classification_rules && python manage.py bootstrap_admin && exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-10000} --worker-class gthread --workers 1 --threads 4 --timeout 120 --access-logfile -"]
