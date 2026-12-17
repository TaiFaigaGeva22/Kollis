"""
מבחן מסכם לסוף ההכשרה.

המבנה מקביל למודול המשובים, בכוונה: מאגר שאלות שנבנה פעם אחת, מבחן
שמורכב ממנו לאימון מסוים, ונוסח שמוקפא ברגע ההרכבה. מי שמכיר את
המשובים מכיר גם את זה.

ההבדל האחד: במשוב הקישור שייך למדריך אחד שממלא על כמה חניכים. כאן
קישור אחד עובר בקבוצה, וכל חניך פותח אותו, מזדהה בשמו, ויוצר מענה
נפרד משלו.
"""

from __future__ import annotations

import secrets

from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.training import models as tm


def make_token() -> str:
    return secrets.token_urlsafe(32)


# ---------------------------------------------------------------- מאגר השאלות

class Question(SoftDeleteModel, TimeStampedModel):
    """
    שאלה במאגר, ללא שיוך ללקוח.

    אותן שאלות משמשות כל לקוח: הכרת הרכב, בטיחות, נהיגת שטח. מה
    שמשתנה בין לקוח ללקוח הוא הבחירה מתוך המאגר, לא השאלות עצמן.
    """

    text = models.TextField("השאלה")
    category = models.CharField(
        "קטגוריה", max_length=80, blank=True,
        help_text="לדוגמה: הכרת הרכב, בטיחות, נהיגת שטח. לנוחות הסינון בלבד.",
    )
    training_types = models.ManyToManyField(
        tm.TrainingType, verbose_name="מתאים לסוגי הדרכה",
        blank=True, related_name="exam_questions",
    )
    is_active = models.BooleanField(
        "פעילה", default=True,
        help_text="שאלה שיצאה משימוש - להוריד את הסימון, לא למחוק. "
                  "מבחנים שכבר נבנו אינם מושפעים.",
    )
    order = models.PositiveIntegerField("סדר תצוגה", default=0)
    notes = models.CharField("הערה פנימית", max_length=200, blank=True)

    class Meta:
        verbose_name = "שאלה במאגר"
        verbose_name_plural = "מאגר שאלות"
        ordering = ["order", "id"]

    def __str__(self) -> str:
        return self.short_text

    @property
    def short_text(self) -> str:
        text = " ".join(self.text.split())
        return text if len(text) <= 70 else text[:67] + "..."

    @property
    def correct_option(self):
        return self.options.filter(is_correct=True).first()

    def clean(self):
        """
        שאלה חייבת תשובה נכונה אחת בדיוק.

        הבדיקה רצה גם כאן וגם במסך הניהול, כי שאלה בלי תשובה נכונה
        שוברת את חישוב הציון בשקט.
        """
        super().clean()
        if not self.pk:
            return
        correct = self.options.filter(is_correct=True).count()
        if correct != 1:
            raise ValidationError(
                "לכל שאלה צריכה להיות תשובה נכונה אחת בדיוק. "
                f"בשאלה הזו סומנו {correct}."
            )


class QuestionOption(models.Model):
    """אפשרות תשובה. בפורמט הקיים של החברה יש ארבע לכל שאלה."""

    question = models.ForeignKey(
        Question, verbose_name="שאלה", on_delete=models.CASCADE, related_name="options"
    )
    text = models.TextField("נוסח התשובה")
    is_correct = models.BooleanField("זו התשובה הנכונה", default=False)
    order = models.PositiveIntegerField("סדר", default=0)

    class Meta:
        verbose_name = "אפשרות תשובה"
        verbose_name_plural = "אפשרויות תשובה"
        ordering = ["order", "id"]

    def __str__(self) -> str:
        return self.text[:60]


# ---------------------------------------------------------------- המבחן

class ExamStatus(models.TextChoices):
    DRAFT = "draft", "טיוטה"
    SENT = "sent", "נשלח"
    CLOSED = "closed", "סגור"


class Exam(TimeStampedModel):
    """המבחן של מופע אימון מסוים."""

    training = models.ForeignKey(
        tm.Training, verbose_name="אימון", on_delete=models.CASCADE, related_name="exams"
    )
    title = models.CharField(
        "כותרת מותאמת", max_length=250, blank=True,
        help_text="אין צורך למלא. הכותרת נבנית לבד משם האימון ושם הלקוח.",
    )
    intro = models.TextField(
        "הנחיות לנבחן", blank=True,
        help_text="טקסט שיופיע בראש המבחן. לדוגמה: «לסמן תשובה אחת בכל שאלה».",
    )
    pass_mark = models.PositiveIntegerField(
        "ציון עובר", default=70,
        help_text="באחוזים. משמש לסימון «עבר» או «לא עבר» במסך התוצאות.",
    )
    status = models.CharField(
        "סטטוס", max_length=20, choices=ExamStatus.choices, default=ExamStatus.DRAFT
    )

    class Meta:
        verbose_name = "מבחן"
        verbose_name_plural = "מבחנים"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.display_title

    @property
    def display_title(self) -> str:
        return self.title or f"מבחן מסכם - {self.training.display_name}"

    @property
    def subtitle(self) -> str:
        return self.training.project.client.name

    @property
    def question_count(self) -> int:
        return self.items.count()

    def add_question(self, question: Question, order: int | None = None):
        """
        מוסיף שאלה מהמאגר למבחן, עם שמירת נוסח.

        הנוסח נשמר פעם אחת ואינו מתעדכן אחר כך, כדי שעריכה של המאגר
        לא תשנה למפרע מבחן שכבר נבחן בו.
        """
        if order is None:
            order = (self.items.aggregate(models.Max("order"))["order__max"] or 0) + 1
        return ExamQuestion.objects.create(
            exam=self, question=question, order=order
        )

    def duplicate_to(self, training, *, by=None) -> "Exam":
        """מעתיק את המבחן למופע אימון אחר, בלי שום מענה."""
        copy = Exam.objects.create(
            training=training,
            title=self.title,
            intro=self.intro,
            pass_mark=self.pass_mark,
            status=ExamStatus.DRAFT,
            created_by=by,
        )
        for item in self.items.all():
            fresh = ExamQuestion.objects.create(
                exam=copy, question=item.question,
                text_snapshot=item.text_snapshot, order=item.order,
            )
            # השמירה מעתיקה אפשרויות טריות מהמאגר. כאן רוצים דווקא את
            # אלה של המבחן המקורי, כולל נוסח שהותאם בו.
            fresh.options.all().delete()
            for option in item.options.all():
                ExamOption.objects.create(
                    item=fresh, text_snapshot=option.text_snapshot,
                    is_correct=option.is_correct, order=option.order,
                )
        return copy


class ExamQuestion(models.Model):
    """שאלה בתוך מבחן, עם נוסח מוקפא."""

    exam = models.ForeignKey(
        Exam, verbose_name="מבחן", on_delete=models.CASCADE, related_name="items"
    )
    question = models.ForeignKey(
        Question, verbose_name="שאלה מהמאגר", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="exam_items",
    )
    text_snapshot = models.TextField(
        "נוסח השאלה", blank=True,
        help_text="מתמלא לבד מהמאגר. לערוך רק כדי לנסח אחרת במבחן הזה.",
    )
    order = models.PositiveIntegerField("סדר", default=0)

    class Meta:
        verbose_name = "שאלה במבחן"
        verbose_name_plural = "שאלות במבחן"
        ordering = ["order", "id"]

    def __str__(self) -> str:
        return self.text_snapshot[:60] or "שאלה בלי נוסח"

    def save(self, *args, **kwargs):
        """
        ממלא לבד את הנוסח ואת ארבע האפשרויות מהמאגר.

        בלי זה, שאלה שנבחרה במסך הניהול נשמרת ריקה: הנבחן רואה מספר
        בלי שאלה ובלי מה לסמן. ההעתקה חייבת לשבת כאן ולא רק בפונקציה
        שמוסיפה שאלה מהקוד, כי המסך אינו עובר דרכה.

        הנוסח נשמר פעם אחת ואינו מתעדכן אחר כך, כדי שעריכה של המאגר
        לא תשנה למפרע מבחן שכבר נבחן בו.
        """
        if self.question_id and not (self.text_snapshot or "").strip():
            self.text_snapshot = self.question.text

        if not self.order and self.exam_id:
            highest = ExamQuestion.objects.filter(
                exam_id=self.exam_id
            ).exclude(pk=self.pk).aggregate(models.Max("order"))["order__max"]
            self.order = (highest or 0) + 1

        super().save(*args, **kwargs)
        self.copy_options_from_bank()

    def copy_options_from_bank(self) -> int:
        """מעתיק את האפשרויות מהמאגר, אם עוד אין כאן אף אחת."""
        if not self.question_id or self.options.exists():
            return 0
        created = 0
        for option in self.question.options.all():
            ExamOption.objects.create(
                item=self,
                text_snapshot=option.text,
                is_correct=option.is_correct,
                order=option.order,
            )
            created += 1
        return created

    @property
    def correct_option(self):
        return self.options.filter(is_correct=True).first()

    @property
    def is_ready(self) -> bool:
        """שאלה מוכנה למבחן: יש לה נוסח, אפשרויות, ותשובה נכונה אחת."""
        return bool(
            (self.text_snapshot or "").strip()
            and self.options.count() >= 2
            and self.options.filter(is_correct=True).count() == 1
        )


class ExamOption(models.Model):
    """אפשרות תשובה בתוך מבחן, עם נוסח מוקפא."""

    item = models.ForeignKey(
        ExamQuestion, verbose_name="שאלה", on_delete=models.CASCADE,
        related_name="options",
    )
    text_snapshot = models.TextField("נוסח התשובה")
    is_correct = models.BooleanField("נכונה", default=False)
    order = models.PositiveIntegerField("סדר", default=0)

    class Meta:
        verbose_name = "אפשרות במבחן"
        verbose_name_plural = "אפשרויות במבחן"
        ordering = ["order", "id"]

    def __str__(self) -> str:
        return self.text_snapshot[:60]

    @property
    def letter(self) -> str:
        """א, ב, ג, ד - כמו בטופס הנייר הקיים."""
        letters = "אבגדהוזחט"
        index = list(self.item.options.values_list("id", flat=True)).index(self.id)
        return letters[index] if index < len(letters) else str(index + 1)


# ---------------------------------------------------------------- הקישור

class ExamLink(TimeStampedModel):
    """
    הקישור שעובר בקבוצה.

    בניגוד לקישור המשוב, שהוא אישי למדריך, הקישור הזה נפתח על ידי
    כמה חניכים. כל אחד מהם מזדהה בשמו ויוצר מענה משלו.
    """

    exam = models.OneToOneField(
        Exam, verbose_name="מבחן", on_delete=models.CASCADE, related_name="link"
    )
    token = models.CharField(
        "אסימון קישור", max_length=64, unique=True, default=make_token, editable=False
    )
    sent_at = models.DateTimeField("נשלח בתאריך", null=True, blank=True)
    expires_at = models.DateTimeField("בתוקף עד", null=True, blank=True)
    is_revoked = models.BooleanField("בוטל", default=False)

    class Meta:
        verbose_name = "קישור למבחן"
        verbose_name_plural = "קישורים למבחן"

    def __str__(self) -> str:
        return f"קישור - {self.exam.display_title}"

    def save(self, *args, **kwargs):
        if not self.expires_at:
            from django.conf import settings
            from django.utils import timezone

            hours = getattr(settings, "EXAM_LINK_VALID_HOURS", 24)
            self.expires_at = timezone.now() + timezone.timedelta(hours=hours)
        super().save(*args, **kwargs)

    @property
    def url(self) -> str:
        from django.conf import settings

        base = getattr(settings, "SITE_BASE_URL", "").rstrip("/")
        return f"{base}/e/{self.token}/"

    @property
    def is_usable(self) -> bool:
        """האם עדיין אפשר להיבחן דרך הקישור."""
        from django.utils import timezone

        if self.is_revoked:
            return False
        if self.expires_at and self.expires_at < timezone.now():
            return False
        return True

    @property
    def closed_reason(self) -> str:
        """למה הקישור סגור, לתצוגה לנבחן שמגיע מאוחר."""
        from django.utils import timezone

        if self.is_revoked:
            return "הקישור בוטל."
        if self.expires_at and self.expires_at < timezone.now():
            return "תוקף הקישור פג."
        return ""

    @property
    def hours_left(self) -> int | None:
        """כמה שעות נותרו, לתצוגה במסכי הניהול."""
        from django.utils import timezone

        if not self.expires_at:
            return None
        remaining = self.expires_at - timezone.now()
        return max(0, int(remaining.total_seconds() // 3600))


# ---------------------------------------------------------------- המענה

class ExamAttempt(TimeStampedModel):
    """
    מענה של חניך אחד.

    החסימה על הגשה כפולה היא על הצמד «שם החניך ומופע האימון»: אותו
    חניך שחוזר לרענון בתאריך אחר נבחן שוב, כי זה מופע אחר.
    """

    link = models.ForeignKey(
        ExamLink, verbose_name="קישור", on_delete=models.CASCADE, related_name="attempts"
    )
    trainee = models.ForeignKey(
        tm.Trainee, verbose_name="חניך", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="exam_attempts",
    )
    full_name = models.CharField("השם שהוקלד", max_length=140)
    token = models.CharField(
        "אסימון אישי", max_length=64, unique=True, default=make_token, editable=False
    )
    started_at = models.DateTimeField("התחיל בתאריך", auto_now_add=True)
    submitted_at = models.DateTimeField("הוגש בתאריך", null=True, blank=True)
    score = models.PositiveIntegerField(
        "ציון", null=True, blank=True, help_text="באחוזים, מחושב בהגשה."
    )

    class Meta:
        verbose_name = "מענה למבחן"
        verbose_name_plural = "מענים למבחן"
        ordering = ["full_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["link", "full_name"], name="exam_one_attempt_per_name"
            )
        ]

    def __str__(self) -> str:
        return f"{self.full_name} - {self.link.exam.display_title}"

    @property
    def is_submitted(self) -> bool:
        return self.submitted_at is not None

    @property
    def passed(self) -> bool | None:
        if self.score is None:
            return None
        return self.score >= self.link.exam.pass_mark

    @property
    def result_url(self) -> str:
        from django.conf import settings

        base = getattr(settings, "SITE_BASE_URL", "").rstrip("/")
        return f"{base}/e/{self.link.token}/t/{self.token}/"

    @property
    def right_count(self) -> int:
        return self.answers.filter(chosen__is_correct=True).count()

    @property
    def total_count(self) -> int:
        return self.link.exam.items.count()

    @property
    def score_display(self) -> str:
        """«5 מתוך 12» - מספר תשובות נכונות, ולא רק אחוז."""
        return f"{self.right_count} מתוך {self.total_count}"

    def grade(self) -> int:
        """מחשב את הציון באחוזים ושומר אותו."""
        total = self.link.exam.items.count()
        if not total:
            self.score = 0
        else:
            right = self.answers.filter(chosen__is_correct=True).count()
            self.score = round(right * 100 / total)
        self.save(update_fields=["score"])
        return self.score

    def publish_to_enrollment(self) -> bool:
        """
        מעביר את הציון לרשומת החניך באימון, אם הוא מזוהה.

        משם הוא מגיע לבדו למשוב ולסיכום, שכבר יודעים להציג ציון מבחן.
        """
        if self.trainee_id is None or self.score is None:
            return False
        enrollment = tm.Enrollment.objects.filter(
            training=self.link.exam.training, trainee_id=self.trainee_id
        ).first()
        if enrollment is None:
            return False
        enrollment.exam_score = self.score
        enrollment.save(update_fields=["exam_score"])
        return True


class ExamAnswer(models.Model):
    """תשובה אחת של חניך אחד לשאלה אחת."""

    attempt = models.ForeignKey(
        ExamAttempt, verbose_name="מענה", on_delete=models.CASCADE,
        related_name="answers",
    )
    item = models.ForeignKey(
        ExamQuestion, verbose_name="שאלה", on_delete=models.CASCADE,
        related_name="answers",
    )
    chosen = models.ForeignKey(
        ExamOption, verbose_name="מה נבחר", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="chosen_in",
    )

    class Meta:
        verbose_name = "תשובה"
        verbose_name_plural = "תשובות"
        ordering = ["item__order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["attempt", "item"], name="exam_one_answer_per_question"
            )
        ]

    def __str__(self) -> str:
        return f"{self.attempt.full_name} - {self.item}"

    @property
    def is_correct(self) -> bool:
        return bool(self.chosen and self.chosen.is_correct)
