"""
יצירת המשתמש הראשון בעת העלייה לאוויר.

נועד לסביבות שבהן אין גישה לטרמינל על השרת (למשל השכבה החינמית של
Render), ולכן אי אפשר להריץ createsuperuser ידנית.

הפקודה קוראת שני משתני סביבה:
    BOOTSTRAP_ADMIN_USERNAME
    BOOTSTRAP_ADMIN_PASSWORD

אם הם לא מוגדרים — הפקודה לא עושה כלום ולא נכשלת, כדי שאפשר יהיה
להשאיר אותה בהרצת ההעלאה לתמיד.

המשתמש נוצר פעם אחת בלבד. אם הוא כבר קיים, הסיסמה שלו לא נדרסת —
כדי ששינוי סיסמה שנעשה מתוך המערכת לא יתבטל בהעלאה הבאה.

** אחרי הכניסה הראשונה: לשנות סיסמה מתוך המערכת, ואז למחוק את שני
   משתני הסביבה. סיסמה שיושבת במשתנה סביבה גלויה לכל מי שיש לו גישה
   ללוח הבקרה. **
"""

import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "יוצר את המשתמש הראשון ממשתני סביבה, אם עוד אינו קיים"

    def handle(self, *args, **options):
        username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "").strip()
        password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")

        if not username or not password:
            self.stdout.write("לא הוגדרו משתני יצירת משתמש — מדלג.")
            return

        User = get_user_model()

        if User.objects.filter(username=username).exists():
            self.stdout.write(f"המשתמש «{username}» כבר קיים — לא נוגע בו.")
            return

        User.objects.create_superuser(
            username=username,
            email=os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "") or "",
            password=password,
        )
        self.stdout.write(self.style.SUCCESS(f"נוצר המשתמש «{username}»."))
        self.stdout.write(self.style.WARNING(
            "לשנות את הסיסמה מתוך המערכת, ואז למחוק את משתני הסביבה "
            "BOOTSTRAP_ADMIN_USERNAME ו-BOOTSTRAP_ADMIN_PASSWORD."
        ))
