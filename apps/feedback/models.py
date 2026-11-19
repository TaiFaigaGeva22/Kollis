"""
מאגר הקריטריונים והמשובים.

מבנה המשוב נגזר מהפורמטים האמיתיים של החברה:
  כותרת + לקוח · פרטי אימון · טבלת קריטריונים (דירוג 1-5 + פירוט מילולי)
  · דגשים לשיפור · דגשים לשימור
"""

import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.training import models as tm


# ---------------------------------------------------------------- מאגר קריטריונים

class Criterion(SoftDeleteModel, TimeStampedModel):
    """
    קריטריון במאגר. הדרישה המפורשת: אפשר להוסיף קריטריונים חדשים בכל רגע.

    קריטריון שכבר לא בשימוש מועבר לארכיון (is_active=False) ולא נמחק —
    כך משובים ישנים שנשענים עליו נשארים שלמים.
    """

    title = models.CharField(
        "כותרת הקריטריון", max_length=200,
        help_text="לדוגמה: «נהיגת שטח»",
    )
    description = models.TextField(
        "משפט מפרט",
        blank=True,
        help_text="המשפט שמופיע מתחת לכותרת. לדוגמה: «תפעול טכני, שימוש בגיר "
                  "ותיבת העברה, קריאת שטח, בחירת נתיב ומעבר מכשולים».",
    )
    category = models.CharField(
        "קטגוריה", max_length=120, blank=True,
        help_text="לקיבוץ בלבד. אפשר להשאיר ריק.",
    )
    training_types = models.ManyToManyField(
        tm.TrainingType,
        verbose_name="רלוונטי לסוגי הדרכה",
        blank=True,
        related_name="criteria",
        help_text="בבניית משוב יוצגו רק הקריטריונים של סוג ההדרכה. "
                  "בלי סימון — הקריטריון יוצג תמיד.",
    )
    is_active = models.BooleanField(
        "פעיל", default=True,
        help_text="קריטריון לא פעיל נשאר במשובים קיימים אך לא מוצע לחדשים.",
    )
    order = models.PositiveIntegerField("סדר תצוגה", default=0)

    class Meta:
        verbose_name = "קריטריון"
        verbose_name_plural = "מאגר קריטריונים"
        ordering = ["order", "title"]

    def __str__(self) -> str:
        return self.title

    @property
    def full_text(self) -> str:
        """הטקסט המלא כפי שהוא מופיע בטבלת המשוב."""
        if self.description:
            return f"{self.title} — {self.description}"
        return self.title


# ---------------------------------------------------------------- תבנית משוב

class FormStatus(models.TextChoices):
    DRAFT = "draft", "בבנייה"
    SENT = "sent", "נשלח למדריכים"
    CLOSED = "closed", "סגור"


class FeedbackForm(TimeStampedModel):
    """
    תבנית המשוב של אימון מסוים — מה שבונה המשוב מרכיב לפני השליחה
    (תשובה 5.13).
    """

    training = models.ForeignKey(
        tm.Training, verbose_name="אימון", on_delete=models.CASCADE, related_name="feedback_forms"
    )
    title = models.CharField(
        "כותרת מותאמת", max_length=250, blank=True,
        help_text="אין צורך למלא. הכותרת נבנית לבד משם האימון ושם הלקוח. "
                  "למלא רק כדי לנסח אחרת במשוב הזה.",
    )
    include_exam_score = models.BooleanField(
        "כלול שורת «מבחן עיוני מסכם»", default=False,
        help_text="שורת ציון בלי פירוט מילולי, כמו בפורמט של הרכבת.",
    )
    status = models.CharField(
        "סטטוס", max_length=20, choices=FormStatus.choices, default=FormStatus.DRAFT
    )
    notes_to_instructor = models.TextField(
        "הערה למדריך", blank=True,
        help_text="טקסט חופשי שיופיע בראש טופס המילוי.",
    )

    # תשובה 4.1 — רשימת החניכים מגיעה לפעמים רק בבוקר האימון.
    instructor_adds_trainees = models.BooleanField(
        "המדריך מזין את שמות החניכים",
        default=True,
        help_text="ברירת המחדל. לא צריך רשימת חניכים לפני השליחה — המדריך "
                  "מזין את השם בראש כל משוב. חניך ששמו והיחידה שלו כבר קיימים "
                  "במערכת ישויך לרשומה הקיימת, כדי לא לשבור את ההיסטוריה שלו. "
                  "לבטל רק כשרשימת החניכים הוזנה מראש.",
    )

    class Meta:
        verbose_name = "תבנית משוב"
        verbose_name_plural = "תבניות משוב"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.display_title

    def clean(self):
        """
        חוסם פתיחת משוב שני על מופע אימון שכבר הוגשו עליו משובים.

        אותו שם אימון חוזר בימים שונים עם קבוצות אחרות. מי שבוחר את
        המופע הישן במקום לפתוח חדש, שולח למדריך קישור שמציג גם את
        החניכים והמשובים של הסבב הקודם — וזה בדיוק מה שקרה בפועל.
        """
        super().clean()
        if self.pk or self.training_id is None:
            return
        if self.training.has_submitted_feedback:
            raise ValidationError({
                "training": "על המופע הזה כבר הוגשו משובים. אם מדובר בקבוצה "
                            "חדשה ביום אחר — צריך לפתוח מופע חדש של האימון, "
                            "אחרת המדריך יראה גם את המשובים הקודמים.",
            })

    # -- נשלף מהאימון, לא מוזן שוב ------------------------------

    @property
    def display_title(self) -> str:
        """
        כותרת המסמך. נבנית משם האימון, ולכן אין צורך להקליד אותה —
        ואין סיכון ששם הלקוח יופיע בה פעמיים.
        """
        return self.title or self.training.name

    @property
    def subtitle(self) -> str:
        return f"{self.training.project.client.name} · משוב נהג"

    @property
    def slots_expected(self) -> int:
        """כמה משבצות מילוי מוצגות למדריך — נקבע באימון."""
        return self.training.expected_trainees or 0

    @property
    def vehicle_display(self) -> str:
        return self.training.vehicle_display

    def duplicate_to(self, training, *, by=None) -> "FeedbackForm":
        """
        מעתיק את התבנית למופע אימון אחר, בלי שום מילוי.

        אותה הדרכה חוזרת שבוע אחר כך עם חניכים אחרים. במקום לבנות את
        אותה רשימת קריטריונים מחדש, מעתיקים — כולל הנוסח שהותאם ידנית,
        שהוא בדיוק מה שלא רוצים להקליד שוב.

        מה שלא מועתק: הקישורים למדריכים והמשובים שמולאו. הם תלויים
        ב-FeedbackAssignment ולא בשורות התבנית, ולכן אין בכלל מסלול
        שדרכו הם יכולים להיגרר לעותק.
        """
        copy = FeedbackForm(
            training=training,
            title=self.title,
            include_exam_score=self.include_exam_score,
            notes_to_instructor=self.notes_to_instructor,
            instructor_adds_trainees=self.instructor_adds_trainees,
            status=FormStatus.DRAFT,
            created_by=by,
        )
        # מפעיל את ההגנה על מופע שכבר הוגשו עליו משובים
        copy.full_clean()
        copy.save()

        for item in self.items.all():
            FeedbackFormCriterion.objects.create(
                form=copy,
                criterion=item.criterion,
                title_snapshot=item.title_snapshot,
                description_snapshot=item.description_snapshot,
                order=item.order,
            )
        return copy

    def add_criterion(self, criterion: Criterion, order: int | None = None):
        """מוסיף קריטריון מהמאגר לתבנית, עם שמירת נוסח."""
        if order is None:
            order = (self.items.aggregate(models.Max("order"))["order__max"] or 0) + 1
        return FeedbackFormCriterion.objects.create(
            form=self,
            criterion=criterion,
            title_snapshot=criterion.title,
            description_snapshot=criterion.description,
            order=order,
        )


class FeedbackFormCriterion(models.Model):
    """
    קריטריון בתוך תבנית, עם שמירת נוסח (snapshot).

    הנוסח נשמר ברגע בניית התבנית, כך שעריכה של המאגר בהמשך לא משנה
    למפרע משובים שכבר נכתבו.
    """

    form = models.ForeignKey(
        FeedbackForm, verbose_name="תבנית", on_delete=models.CASCADE, related_name="items"
    )
    criterion = models.ForeignKey(
        Criterion,
        verbose_name="קריטריון מהמאגר",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="form_items",
    )
    title_snapshot = models.CharField(
        "כותרת", max_length=200, blank=True,
        help_text="מתמלא לבד מהקריטריון שנבחר. למלא רק כדי לנסח אחרת "
                  "במשוב הזה בלבד.",
    )
    description_snapshot = models.TextField(
        "פירוט מתחת לכותרת", blank=True,
        help_text="גם הוא מתמלא לבד מהמאגר.",
    )
    order = models.PositiveIntegerField("סדר", default=0)

    class Meta:
        verbose_name = "קריטריון בתבנית"
        verbose_name_plural = "קריטריונים בתבנית"
        ordering = ["order", "id"]

    def __str__(self) -> str:
        return self.title_snapshot

    def save(self, *args, **kwargs):
        """
        ממלא לבד את כל מה שאפשר: הנוסח מהמאגר, והסדר לפי מה שכבר קיים.

        בלי זה, קריטריון שנבחר מהמאגר היה נשמר בלי כותרת ובלי פירוט,
        והמדריך היה מקבל שורה ריקה. הנוסח נשמר פעם אחת ולא מתעדכן
        אחר כך, כדי שעריכת המאגר לא תשנה משובים קיימים.
        """
        if self.criterion is not None:
            if not (self.title_snapshot or "").strip():
                self.title_snapshot = self.criterion.title
            if not (self.description_snapshot or "").strip():
                self.description_snapshot = self.criterion.description

        if not self.order and self.form_id:
            highest = FeedbackFormCriterion.objects.filter(
                form_id=self.form_id
            ).exclude(pk=self.pk).aggregate(models.Max("order"))["order__max"]
            self.order = (highest or 0) + 1

        super().save(*args, **kwargs)

    @property
    def preview(self) -> str:
        """הנוסח שיוצג למדריך ובמסמך."""
        if self.description_snapshot:
            return f"{self.title_snapshot} — {self.description_snapshot}"
        return self.title_snapshot

    @property
    def full_text(self) -> str:
        if self.description_snapshot:
            return f"{self.title_snapshot} — {self.description_snapshot}"
        return self.title_snapshot


# ---------------------------------------------------------------- שיבוץ מילוי

def make_token() -> str:
    return secrets.token_urlsafe(32)


class FeedbackAssignment(TimeStampedModel):
    """
    הקישור האישי שנשלח למדריך. אין חשבון ואין סיסמה — הקישור עצמו הוא
    ההרשאה (תשובות 1.3, 11.5).
    """

    form = models.ForeignKey(
        FeedbackForm, verbose_name="תבנית", on_delete=models.CASCADE, related_name="assignments"
    )
    instructor = models.ForeignKey(
        tm.Instructor, verbose_name="מדריך", on_delete=models.PROTECT, related_name="feedback_assignments"
    )
    token = models.CharField(
        "אסימון קישור", max_length=64, unique=True, default=make_token, editable=False
    )
    sent_at = models.DateTimeField("נשלח בתאריך", null=True, blank=True)
    opened_at = models.DateTimeField("נפתח לראשונה", null=True, blank=True)
    expires_at = models.DateTimeField("בתוקף עד", null=True, blank=True)
    is_revoked = models.BooleanField("בוטל", default=False)

    # באימון אחד יכולים להיות כמה מדריכים, שמחלקים ביניהם את החניכים.
    # בלי החלוקה הזאת כל מדריך ראה את כל החניכים של האימון, ולא יכול
    # היה להגיש כל עוד לא מילא גם את אלה של חברו.
    slots = models.PositiveIntegerField(
        "כמה חניכים המדריך הזה ממלא",
        default=0,
        help_text="מדריך יחיד — להשאיר 0, ואז נלקח מספר החניכים של "
                  "האימון. כמה מדריכים וידוע מראש איך מתחלקים — לרשום "
                  "למשל 2 ו-3. כמה מדריכים ולא ידוע — להשאיר 0 בשניהם, "
                  "וכל אחד ימלא כמה שצריך ויגיש כשסיים.",
    )

    class Meta:
        verbose_name = "שיבוץ מילוי משוב"
        verbose_name_plural = "שיבוצי מילוי משוב"
        unique_together = [("form", "instructor")]
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.instructor.full_name} · {self.form.title}"

    def save(self, *args, **kwargs):
        if not self.expires_at:
            days = getattr(settings, "FEEDBACK_LINK_VALID_DAYS", 60)
            self.expires_at = timezone.now() + timezone.timedelta(days=days)
        super().save(*args, **kwargs)

    @property
    def url(self) -> str:
        base = getattr(settings, "SITE_BASE_URL", "").rstrip("/")
        return f"{base}/f/{self.token}/"

    @property
    def is_open_ended(self) -> bool:
        """
        המדריך ממלא כמה שצריך, בלי מספר שנקבע מראש.

        זה המצב כשיש כמה מדריכים באימון ולא ידוע מראש איך הם מתחלקים.
        חלוקה שרירותית הייתה חוסמת את מי שקיבל פחות חניכים מהצפוי.
        """
        if self.slots:
            return False
        return self.form.assignments.count() > 1

    @property
    def slots_expected(self) -> int:
        """כמה משבצות מילוי המדריך הזה רואה. 0 = כמה שצריך."""
        if self.is_open_ended:
            return 0
        return self.slots or self.form.slots_expected

    def own_enrollments(self):
        """
        החניכים שהמדריך הזה אחראי עליהם — ורק הם.

        באימון עם שני מדריכים, כל אחד ממלא על חלק אחר. מדריך שרואה גם
        את החניכים של חברו אינו יכול להגיש (חסרים לו משובים שאינם
        שלו), וגם נחשף למשובים שלא נוגעים לו.

        השיוך נקבע לפי המשוב: חניך שייך למדריך שפתח עליו משוב. חניך
        שעוד לא נתפס על ידי אף מדריך גלוי לכולם, כדי שרשימה שהוזנה
        מראש תמשיך לעבוד.
        """
        from apps.training.models import Enrollment

        mine = models.Q(feedback_responses__assignment=self)
        free = models.Q(feedback_responses__isnull=True)
        return (
            Enrollment.objects.filter(training=self.form.training)
            .filter(mine | free)
            .select_related("trainee")
            .distinct()
            .order_by("serial", "trainee__full_name")
        )

    @property
    def is_usable(self) -> bool:
        if self.is_revoked:
            return False
        if self.expires_at and self.expires_at < timezone.now():
            return False
        return True


# ---------------------------------------------------------------- מענה משוב

class ResponseStatus(models.TextChoices):
    """תשובה 5.11 — טיוטה ← הוגש ← אושר ← נשלח."""

    DRAFT = "draft", "טיוטה"
    SUBMITTED = "submitted", "הוגש"
    APPROVED = "approved", "אושר"
    SENT = "sent", "נשלח ללקוח"


MIN_NOTES_PER_TYPE = 2   # תשובה 5.8 — לפחות שני דגשים מכל סוג


class FeedbackResponse(TimeStampedModel):
    """משוב אחד, של מדריך אחד, על חניך אחד."""

    assignment = models.ForeignKey(
        FeedbackAssignment, verbose_name="שיבוץ", on_delete=models.CASCADE, related_name="responses"
    )
    enrollment = models.ForeignKey(
        tm.Enrollment, verbose_name="חניך באימון", on_delete=models.CASCADE, related_name="feedback_responses"
    )
    status = models.CharField(
        "סטטוס", max_length=20, choices=ResponseStatus.choices, default=ResponseStatus.DRAFT
    )
    exam_score = models.PositiveIntegerField(
        "ציון מבחן עיוני", null=True, blank=True,
        validators=[MaxValueValidator(100)],
    )

    submitted_at = models.DateTimeField("הוגש בתאריך", null=True, blank=True)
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
    reviewer_notes = models.TextField(
        "הערות פנימיות", blank=True,
        help_text="לא מופיע במסמך שיוצא ללקוח.",
    )

    class Meta:
        verbose_name = "משוב"
        verbose_name_plural = "משובים"
        unique_together = [("assignment", "enrollment")]
        ordering = ["enrollment__serial", "enrollment__trainee__full_name"]

    def __str__(self) -> str:
        return f"{self.enrollment.trainee.full_name} · {self.assignment.instructor.full_name}"

    # -- נוחות --------------------------------------------------

    @property
    def trainee(self) -> tm.Trainee:
        return self.enrollment.trainee

    @property
    def training(self) -> tm.Training:
        return self.enrollment.training

    @property
    def instructor(self) -> tm.Instructor:
        return self.assignment.instructor

    @property
    def is_editable_by_instructor(self) -> bool:
        return self.status == ResponseStatus.DRAFT

    @property
    def average_score(self):
        scores = [r.score for r in self.ratings.all() if r.score is not None]
        if not scores:
            return None
        return round(sum(scores) / len(scores), 2)

    def notes_of(self, note_type: str):
        return self.notes.filter(note_type=note_type)

    # -- ולידציה לפני הגשה ---------------------------------------

    def missing_for_submit(self) -> list[str]:
        """
        תשובה 5.6 — הכל חובה. מחזיר רשימת מה שחסר, ריק אם אפשר להגיש.
        """
        problems = []
        items = list(self.assignment.form.items.all())
        ratings = {r.form_criterion_id: r for r in self.ratings.all()}

        for item in items:
            rating = ratings.get(item.id)
            if rating is None or rating.score is None:
                problems.append(f"חסר דירוג: {item.title_snapshot}")
            elif not (rating.comment or "").strip():
                problems.append(f"חסר פירוט מילולי: {item.title_snapshot}")

        improve = self.notes.filter(note_type=NoteType.IMPROVE).exclude(text="").count()
        maintain = self.notes.filter(note_type=NoteType.MAINTAIN).exclude(text="").count()
        if improve < MIN_NOTES_PER_TYPE:
            problems.append(f"נדרשים לפחות {MIN_NOTES_PER_TYPE} דגשים לשיפור (יש {improve})")
        if maintain < MIN_NOTES_PER_TYPE:
            problems.append(f"נדרשים לפחות {MIN_NOTES_PER_TYPE} דגשים לשימור (יש {maintain})")

        if self.assignment.form.include_exam_score and self.exam_score is None:
            problems.append("חסר ציון מבחן עיוני")

        return problems

    def submit(self):
        problems = self.missing_for_submit()
        if problems:
            raise ValidationError(problems)
        self.status = ResponseStatus.SUBMITTED
        self.submitted_at = timezone.now()
        self.save(update_fields=["status", "submitted_at", "updated_at"])

    def approve(self, by=None):
        self.status = ResponseStatus.APPROVED
        self.approved_at = timezone.now()
        self.approved_by = by
        self.save(update_fields=["status", "approved_at", "approved_by", "updated_at"])
        self.publish_exam_score()

    def publish_exam_score(self):
        """
        מעביר את ציון המבחן שהמדריך הזין אל שיוך החניך לאימון.

        הציון מוזן במשוב, אבל טבלת «ציוני מבחנים» בסיכום נשענת על השיוך —
        שם הוא מרוכז לכל החניכים באימון, גם למי שאין עליו משוב. האישור הוא
        הרגע שבו הציון הופך לרשמי, ולכן זה מקום ההעברה.
        """
        if self.exam_score is None:
            return
        if self.enrollment.exam_score == self.exam_score:
            return
        self.enrollment.exam_score = self.exam_score
        self.enrollment.save(update_fields=["exam_score"])


class FeedbackRating(models.Model):
    """שורה אחת בטבלת הקריטריונים: דירוג 1-5 + פירוט מילולי."""

    response = models.ForeignKey(
        FeedbackResponse, verbose_name="משוב", on_delete=models.CASCADE, related_name="ratings"
    )
    form_criterion = models.ForeignKey(
        FeedbackFormCriterion, verbose_name="קריטריון", on_delete=models.CASCADE, related_name="ratings"
    )
    score = models.PositiveSmallIntegerField(
        "דירוג",
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text="1 = נמוך, 5 = גבוה (תשובה 5.4).",
    )
    comment = models.TextField("פירוט מילולי", blank=True)

    class Meta:
        verbose_name = "דירוג קריטריון"
        verbose_name_plural = "דירוגי קריטריונים"
        unique_together = [("response", "form_criterion")]
        ordering = ["form_criterion__order"]

    def __str__(self) -> str:
        return f"{self.form_criterion.title_snapshot}: {self.score or '—'}"


class NoteType(models.TextChoices):
    IMPROVE = "improve", "דגש לשיפור"
    MAINTAIN = "maintain", "דגש לשימור"


class FeedbackNote(models.Model):
    """תשובה 5.8 — לפחות שני דגשים מכל סוג, עם אפשרות ליותר."""

    response = models.ForeignKey(
        FeedbackResponse, verbose_name="משוב", on_delete=models.CASCADE, related_name="notes"
    )
    note_type = models.CharField("סוג", max_length=20, choices=NoteType.choices)
    text = models.TextField("תוכן")
    order = models.PositiveIntegerField("סדר", default=0)

    class Meta:
        verbose_name = "דגש"
        verbose_name_plural = "דגשים"
        ordering = ["note_type", "order", "id"]

    def __str__(self) -> str:
        return f"{self.get_note_type_display()}: {self.text[:60]}"
