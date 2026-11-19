"""
התראות במייל על משובים שהוגשו.

בלי זה אף אחד לא יודע שהמדריך סיים, וצריך להיכנס למערכת ולבדוק. עם
זה — ברגע שהמדריך לוחץ «שליחה», ההודעה מגיעה למי שאחראי על הבקרה.

כל עוד לא הוגדר שרת דואר, ההודעות נכתבות ליומן השרת במקום להישלח.
הקוד זהה בשני המצבים, ולכן ברגע שיוגדרו פרטי השרת ההתראות מתחילות
לצאת בלי שינוי קוד.

שליחה שנכשלת לעולם לא מפילה את ההגשה: המדריך סיים את עבודתו, ותקלת
דואר היא לא סיבה להציג לו שגיאה או לאבד את מה שמילא.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)


def _recipients() -> list[str]:
    return [a.strip() for a in getattr(settings, "FEEDBACK_NOTIFY_EMAILS", []) if a.strip()]


def notify_feedback_submitted(assignment, count: int) -> bool:
    """
    מודיע שמדריך סיים והגיש. מחזיר True אם ההודעה נשלחה.

    assignment — הקישור שדרכו הוגש, count — כמה משובים נכללו בהגשה.
    """
    to = _recipients()
    if not to:
        return False

    training = assignment.form.training
    client = training.project.client
    base = getattr(settings, "SITE_BASE_URL", "").rstrip("/")
    review_url = f"{base}/admin/feedback/feedbackresponse/?assignment__id__exact={assignment.pk}"

    subject = f"[קוליס] {assignment.instructor.full_name} הגיש {count} משובים — {training.display_name}"
    body = "\n".join([
        f"המדריך {assignment.instructor.full_name} סיים למלא ושלח {count} משובים.",
        "",
        f"אימון:  {training.display_name}",
        f"לקוח:   {client.name}",
        f"תאריך:  {training.date_range_display or 'לא נקבע'}",
        "",
        "לבקרה ולאישור:",
        review_url,
        "",
        "— הודעה אוטומטית ממערכת קוליס",
    ])

    try:
        send_mail(
            subject=subject,
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=to,
            fail_silently=False,
        )
    except Exception:
        # ההגשה כבר נשמרה. תקלת דואר לא תציג למדריך שגיאה.
        logger.exception("שליחת התראה על הגשת משובים נכשלה")
        return False
    return True
