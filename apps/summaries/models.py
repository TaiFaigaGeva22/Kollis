"""
סיכום אימון.

המבנה נגזר משני הסיכומים האמיתיים (רכבת–מתחמים, רשות העתיקות):
  כותרת + לקוח · תאריכים · כמות חניכים · כמות מדריכים · סוג רכב
  · שמות החניכים · לו״ז ותכנים לפי ימים · אירועים חריגים
  · טבלת ציוני מבחנים · לקחים · דגשים לשיפור ולשימור (חניכים ומדריכים)

מה שהמערכת מוסיפה מעבר לוורד הקיים: ממוצע קבוצתי לכל קריטריון,
מחושב מהמשובים המאושרים (תשובה 5.9).
"""

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.feedback.models import NoteType, ResponseStatus
from apps.training import models as tm


class SummaryStatus(models.TextChoices):
    DRAFT = "draft", "טיוטה"
    APPROVED = "approved", "אושר"
    SENT = "sent", "נשלח ללקוח"


class TrainingSummary(TimeStampedModel):
    training = models.OneToOneField(
        tm.Training, verbose_name="אימון", on_delete=models.CASCADE, related_name="summary"
    )

    title = models.CharField(
        "כותרת מותאמת", max_length=250, blank=True,
        help_text="אין צורך למלא. הכותרת נבנית לבד משם האימון. "
                  "למלא רק כדי לנסח אחרת בסיכום הזה.",
    )

    exceptional_events = models.TextField(
        "אירועים חריגים", blank=True,
        help_text="אם אין - לכתוב «ללא».",
    )

    lessons = models.TextField(
        "לקחים", blank=True,
        help_text="בלוק חופשי. אפשר להשאיר ריק אם לא רלוונטי לסיכום הזה.",
    )

    # --- סיכום חניכים -------------------------------------------------
    trainee_summary = models.TextField("סיכום חניכים - פתיח", blank=True)
    trainee_maintain = models.TextField("דגשים לשימור (חניכים)", blank=True)
    trainee_improve = models.TextField("דגשים לשיפור (חניכים)", blank=True)

    # --- סיכום מדריכים ------------------------------------------------
    instructor_summary = models.TextField("סיכום מדריכים", blank=True)
    instructor_maintain = models.TextField("דגשים לשימור (מדריכים)", blank=True)
    instructor_improve = models.TextField("דגשים לשיפור (מדריכים)", blank=True)

    closing_note = models.TextField(
        "פסקת סיום", blank=True,
        help_text="הפסקה שלפני החתימה. החתימה «מצפים לאימון הבא, צוות Kollis» "
                  "נוספת אוטומטית.",
    )

    include_criteria_averages = models.BooleanField(
        "כלול ממוצע קבוצתי לכל קריטריון", default=True
    )
    include_exam_table = models.BooleanField("כלול טבלת ציוני מבחנים", default=True)

    status = models.CharField(
        "סטטוס", max_length=20, choices=SummaryStatus.choices, default=SummaryStatus.DRAFT
    )
    approved_at = models.DateTimeField("אושר בתאריך", null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="אושר על ידי",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    sent_at = models.DateTimeField("נשלח ללקוח", null=True, blank=True)

    class Meta:
        verbose_name = "סיכום אימון"
        verbose_name_plural = "סיכומי אימון"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.display_title

    @property
    def display_title(self) -> str:
        """נבנית משם האימון, ולכן אין צורך להקליד אותה."""
        return self.title or f"סיכום - {self.training.name}"

    # -- נתונים מחושבים -------------------------------------------------

    @property
    def client(self) -> tm.Client:
        return self.training.project.client

    @property
    def trainee_names(self) -> list[str]:
        return [e.trainee.full_name for e in self.training.enrollments.select_related("trainee")]

    @property
    def exam_rows(self) -> list[dict]:
        """טבלת «ציוני מבחנים»: מס״ד | שם נהג | ציון."""
        rows = []
        for index, enrollment in enumerate(
            self.training.enrollments.select_related("trainee"), start=1
        ):
            rows.append({
                "serial": enrollment.serial or index,
                "name": enrollment.trainee.full_name,
                "score": enrollment.exam_score,
            })
        return rows

    def approved_responses(self):
        """כל המשובים של האימון שכבר אושרו."""
        from apps.feedback.models import FeedbackResponse

        return FeedbackResponse.objects.filter(
            enrollment__training=self.training,
            status__in=[ResponseStatus.APPROVED, ResponseStatus.SENT],
        ).select_related("enrollment__trainee", "assignment__instructor")

    def criteria_averages(self) -> list[dict]:
        """
        ממוצע קבוצתי לכל קריטריון — התוצר שהוורד הקיים לא נותן.
        מקבץ לפי נוסח הקריטריון, כדי שגם משובים מתבניות שונות יתאחדו.
        """
        buckets: dict[str, list[int]] = {}
        order: dict[str, int] = {}

        for response in self.approved_responses().prefetch_related("ratings__form_criterion"):
            for rating in response.ratings.all():
                if rating.score is None:
                    continue
                key = rating.form_criterion.title_snapshot
                buckets.setdefault(key, []).append(rating.score)
                order.setdefault(key, rating.form_criterion.order)

        results = []
        for title, scores in buckets.items():
            results.append({
                "title": title,
                "average": round(sum(scores) / len(scores), 2),
                "count": len(scores),
                "order": order.get(title, 0),
            })
        results.sort(key=lambda row: (row["order"], row["title"]))
        return results

    def collected_notes(self, note_type: str) -> list[dict]:
        """
        כל הדגשים שכתבו המדריכים במשובים — מוצג למי שכותב את הסיכום
        כעזר, ולא נכנס אוטומטית לטקסט.
        """
        collected = []
        for response in self.approved_responses().prefetch_related("notes"):
            for note in response.notes.all():
                if note.note_type != note_type:
                    continue
                collected.append({
                    "trainee": response.enrollment.trainee.full_name,
                    "instructor": response.assignment.instructor.full_name,
                    "text": note.text,
                })
        return collected

    def improve_notes_from_feedback(self) -> list[dict]:
        return self.collected_notes(NoteType.IMPROVE)

    def maintain_notes_from_feedback(self) -> list[dict]:
        return self.collected_notes(NoteType.MAINTAIN)

    # -- מעברי סטטוס ----------------------------------------------------

    def approve(self, by=None):
        self.status = SummaryStatus.APPROVED
        self.approved_at = timezone.now()
        self.approved_by = by
        self.save(update_fields=["status", "approved_at", "approved_by", "updated_at"])
