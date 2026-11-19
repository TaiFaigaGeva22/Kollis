"""
עמוד השדרה של המערכת: לקוח ← פרויקט ← אימון ← יום (אושר בתשובה 3.1),
לצד מדריכים וחניכים.
"""

from django.db import models
from django.utils import timezone

from apps.core.models import SoftDeleteModel, TimeStampedModel


# ---------------------------------------------------------------- סוגי הדרכה

class Vehicle(TimeStampedModel):
    """
    מאגר סוגי הרכב. באימון אחד יכולים לשמש כמה סוגים, ולכן זו רשימה
    לבחירה ולא שדה טקסט — כדי שאותו רכב ייכתב תמיד באותו נוסח.
    """

    name = models.CharField("סוג רכב", max_length=160, unique=True)
    is_active = models.BooleanField("פעיל", default=True)
    order = models.PositiveIntegerField("סדר תצוגה", default=0)
    notes = models.CharField("הערה", max_length=200, blank=True)

    class Meta:
        verbose_name = "סוג רכב"
        verbose_name_plural = "מאגר סוגי רכב"
        ordering = ["order", "name"]

    def __str__(self) -> str:
        return self.name


class Course(TimeStampedModel):
    """
    מאגר שמות האימונים.

    אותו שם חוזר על עצמו לאורך השנה — «רענון קיץ» יכול להתקיים בשלושה
    ימים שונים עם חניכים אחרים. השם נשמר כאן פעם אחת ונבחר מרשימה,
    והאימון עצמו הוא המופע: אותו שם, תאריך אחר, חניכים אחרים.
    """

    name = models.CharField("שם האימון", max_length=200, unique=True)
    is_active = models.BooleanField("פעיל", default=True)
    order = models.PositiveIntegerField("סדר תצוגה", default=0)
    notes = models.CharField("הערה", max_length=200, blank=True)

    class Meta:
        verbose_name = "שם אימון"
        verbose_name_plural = "מאגר שמות אימון"
        ordering = ["order", "name"]

    def __str__(self) -> str:
        return self.name


class TrainingType(TimeStampedModel):
    """
    תשובה 3.6 — נהיגת שטח, נהיגת כביש, משולב, הטסת רחפנים.
    שמור כטבלה ולא כרשימה קשיחה, כדי שאפשר יהיה להוסיף סוג בלי לגעת בקוד.
    """

    name = models.CharField("שם סוג ההדרכה", max_length=100, unique=True)
    short_code = models.CharField("קוד מקוצר", max_length=20, blank=True)
    is_active = models.BooleanField("פעיל", default=True)
    order = models.PositiveIntegerField("סדר תצוגה", default=0)

    class Meta:
        verbose_name = "סוג הדרכה"
        verbose_name_plural = "סוגי הדרכה"
        ordering = ["order", "name"]

    def __str__(self) -> str:
        return self.name


# ---------------------------------------------------------------- לקוחות

class Client(SoftDeleteModel, TimeStampedModel):
    name = models.CharField("שם הלקוח", max_length=200)
    company_id = models.CharField("ח.פ", max_length=30, blank=True)
    contact_name = models.CharField("איש קשר", max_length=120, blank=True)
    contact_role = models.CharField("תפקיד איש הקשר", max_length=120, blank=True)
    phone = models.CharField("טלפון", max_length=40, blank=True)
    email = models.EmailField("דוא״ל", blank=True)
    payment_terms = models.CharField("תנאי תשלום", max_length=100, blank=True)
    country = models.CharField("מדינה", max_length=80, default="ישראל", blank=True)
    requires_nda = models.BooleanField("דורש הסכם סודיות", default=False)
    special_requirements = models.TextField("דרישות מיוחדות", blank=True)
    notes = models.TextField("הערות", blank=True)

    class Meta:
        verbose_name = "לקוח"
        verbose_name_plural = "לקוחות"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


# ---------------------------------------------------------------- מדריכים

class EmploymentType(models.TextChoices):
    EMPLOYEE = "employee", "שכיר"
    INVOICE = "invoice", "חשבונית"
    RESERVIST = "reservist", "מילואימניק"
    GUEST = "guest", "מדריך אורח"


class Instructor(SoftDeleteModel, TimeStampedModel):
    """
    שדות לפי תשובה 2.1. מדריך אינו משתמש במערכת — הוא מקבל קישור אישי בלבד
    (תשובות 1.3, 11.5).
    """

    full_name = models.CharField("שם מלא", max_length=140)
    phone = models.CharField("טלפון", max_length=40, blank=True)
    email = models.EmailField("דוא״ל", blank=True)

    completed_instructor_course = models.BooleanField("עבר סדרת מדריכים", default=False)
    from_mobility_unit = models.BooleanField("מיחידת הניוד", default=False)

    employment_type = models.CharField(
        "תנאי העסקה", max_length=20, choices=EmploymentType.choices, blank=True
    )

    equipment_size = models.CharField("מידה לציוד", max_length=40, blank=True)
    languages = models.CharField("שפות", max_length=200, blank=True)

    # תשובה 2.4 — גלוי רק למי שסומן «רשאי לראות תעריפים ושכר».
    day_rate = models.DecimalField(
        "תעריף ליום", max_digits=10, decimal_places=2, null=True, blank=True
    )

    is_active = models.BooleanField(
        "פעיל לשיבוץ",
        default=True,
        help_text="תשובה 1.5 — מדריך שמפסיק לעבוד יורד מהאפשרויות לשיבוץ, "
                  "והמשובים שכתב נשמרים.",
    )
    notes = models.TextField("הערות", blank=True)

    class Meta:
        verbose_name = "מדריך"
        verbose_name_plural = "מדריכים"
        ordering = ["full_name"]

    def __str__(self) -> str:
        return self.full_name


class InstructorDocumentType(models.TextChoices):
    AGREEMENT = "agreement", "הסכם עבודה (חו״ל)"
    PASSPORT = "passport", "צילום דרכון"
    INSURANCE = "insurance", "ביטוח"
    OTHER = "other", "אחר"


class InstructorDocument(TimeStampedModel):
    """תשובה 2.5 — הסכם לפרויקטי חו״ל, צילום דרכון, ביטוח."""

    instructor = models.ForeignKey(
        Instructor, verbose_name="מדריך", on_delete=models.CASCADE, related_name="documents"
    )
    doc_type = models.CharField(
        "סוג מסמך", max_length=20, choices=InstructorDocumentType.choices
    )
    file = models.FileField("קובץ", upload_to="instructors/%Y/")
    title = models.CharField("כותרת", max_length=200, blank=True)
    valid_until = models.DateField("בתוקף עד", null=True, blank=True)
    notes = models.TextField("הערות", blank=True)

    class Meta:
        verbose_name = "מסמך מדריך"
        verbose_name_plural = "מסמכי מדריכים"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.instructor} · {self.get_doc_type_display()}"


# ---------------------------------------------------------------- פרויקטים

class ProjectStatus(models.TextChoices):
    """תשובה 3.4 — הרשימה שאושרה."""

    INQUIRY = "inquiry", "פנייה"
    QUOTE = "quote", "הצעת מחיר"
    APPROVED = "approved", "אושר"
    STAFFED = "staffed", "שובץ"
    IN_PROGRESS = "in_progress", "בביצוע"
    DONE = "done", "הסתיים"
    FEEDBACK_SUBMITTED = "feedback_submitted", "משובים הוגשו"
    REPORT_SENT = "report_sent", "דוח נשלח"
    INVOICED = "invoiced", "חשבונית"


class Project(SoftDeleteModel, TimeStampedModel):
    """
    תשובה 3.3 — חוץ משם ולקוח, כל השאר לא חובה. שדה חסר מסומן כלא-מלא
    ולא חוסם עבודה.
    """

    name = models.CharField("שם הפרויקט", max_length=200)
    client = models.ForeignKey(
        Client, verbose_name="לקוח", on_delete=models.PROTECT, related_name="projects"
    )
    training_type = models.ForeignKey(
        TrainingType,
        verbose_name="סוג הדרכה",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="projects",
    )
    location = models.CharField(
        "מיקום", max_length=200, blank=True,
        help_text="המקום שממנו יוצאים כל האימונים בפרויקט.",
    )
    country = models.CharField("מדינה", max_length=80, default="ישראל", blank=True)
    status = models.CharField(
        "סטטוס", max_length=30, choices=ProjectStatus.choices, default=ProjectStatus.INQUIRY
    )
    notes = models.TextField("הערות", blank=True)

    class Meta:
        verbose_name = "פרויקט"
        verbose_name_plural = "פרויקטים"
        ordering = ["-created_at", "name"]

    def __str__(self) -> str:
        return f"{self.client.name} · {self.name}"

    @property
    def is_abroad(self) -> bool:
        return bool(self.country) and self.country.strip() != "ישראל"

    # התאריכים אינם מוזנים בפרויקט אלא נגזרים מהאימונים שבו. כך אין
    # מצב שהפרויקט אומר דבר אחד והאימונים אומרים אחר.

    @property
    def start_date(self):
        dates = [t.start_date for t in self.trainings.all() if t.start_date]
        return min(dates) if dates else None

    @property
    def end_date(self):
        dates = [
            t.end_date or t.start_date for t in self.trainings.all()
            if (t.end_date or t.start_date)
        ]
        return max(dates) if dates else None

    @property
    def date_range_display(self) -> str:
        start, end = self.start_date, self.end_date
        if not start:
            return ""
        if not end or end == start:
            return f"{start.day}.{start.month}.{start.year}"
        return f"{start.day}.{start.month}.{start.year} – {end.day}.{end.month}.{end.year}"

    def missing_fields(self) -> list[str]:
        """מה עוד לא מולא — מוצג כתזכורת, לא כחסימה."""
        missing = []
        if not self.training_type:
            missing.append("סוג הדרכה")
        if not self.location:
            missing.append("מיקום")
        if not self.trainings.exists():
            missing.append("אימונים")
        return missing


# ---------------------------------------------------------------- אימונים

class Training(SoftDeleteModel, TimeStampedModel):
    project = models.ForeignKey(
        Project, verbose_name="פרויקט", on_delete=models.CASCADE, related_name="trainings"
    )
    course = models.ForeignKey(
        Course,
        verbose_name="שם האימון",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="trainings",
        help_text="נבחר מהמאגר. אותו שם יכול לחזור בכמה תאריכים — כל תאריך "
                  "הוא מופע נפרד עם חניכים ומשובים משלו.",
    )
    name = models.CharField(
        "שם האימון (טקסט)", max_length=200, blank=True,
        help_text="מתמלא לבד מהשם שנבחר במאגר.",
    )

    start_date = models.DateField(
        "תאריך התחלה", null=True, blank=True,
        help_text="התאריך הוא שמבדיל בין מופע למופע של אותו שם אימון.",
    )
    end_date = models.DateField("תאריך סיום", null=True, blank=True)

    # באימון אחד יכולים לשמש כמה סוגי רכב
    vehicles = models.ManyToManyField(
        Vehicle,
        verbose_name="סוגי רכב",
        blank=True,
        related_name="trainings",
        help_text="לבחור מהמאגר. אפשר כמה.",
    )

    expected_trainees = models.PositiveIntegerField(
        "מספר חניכים", null=True, blank=True,
        help_text="כמה משובים המדריך אמור למלא. משמש גם כמשבצות בטופס שלו.",
    )

    # ---- תעודה ----
    certificate_template = models.ForeignKey(
        "certificates.CertificateTemplate",
        verbose_name="תבנית תעודה",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="trainings",
        help_text="אם ריק — תשמש תבנית ברירת המחדל.",
    )
    certificate_course_name = models.CharField(
        "שם הקורס בתעודה", max_length=200, blank=True,
        help_text="השם כפי שהוא צריך להופיע על התעודה. לדוגמה: "
                  "«רענון קיץ — נהיגה מתקדמת». אם ריק — ישמש שם האימון.",
    )

    notes = models.TextField("הערות", blank=True)

    class Meta:
        verbose_name = "אימון"
        verbose_name_plural = "אימונים"
        ordering = ["-start_date", "name"]

    def save(self, *args, **kwargs):
        """שומר עותק טקסטואלי של השם, כדי שהמסמכים לא יישענו על קישור."""
        if self.course_id:
            self.name = self.course.name
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        """
        התאריך הוא חלק מהזיהוי. בלעדיו שלושה מופעים של «רענון קיץ»
        נראים זהים בכל רשימת בחירה, וקל לבחור בטעות את הסבב הקודם.
        """
        span = self.date_range_display
        label = f"{self.project.client.name} · {self.display_name}"
        return f"{label} · {span}" if span else label

    def open_new_round(self, *, by=None, start_date=None, with_template=True):
        """
        פותח מופע חדש של אותו אימון: אותו שם, אותו פרויקט, אותם רכבים —
        בלי חניכים ובלי משובים.

        זה מה שנדרש כשאותה הדרכה חוזרת ביום אחר עם קבוצה אחרת. שימוש
        חוזר באותו מופע גורר את החניכים והמשובים של הסבב הקודם אל
        הקישור שנשלח למדריך.
        """
        fresh = Training.objects.create(
            project=self.project,
            course=self.course,
            name=self.name,
            start_date=start_date,
            expected_trainees=self.expected_trainees,
            certificate_template=self.certificate_template,
            certificate_course_name=self.certificate_course_name,
            created_by=by,
        )
        fresh.vehicles.set(self.vehicles.all())

        template = self.feedback_forms.first() if with_template else None
        if template:
            template.duplicate_to(fresh, by=by)
        return fresh

    @property
    def display_name(self) -> str:
        return self.course.name if self.course_id else self.name

    @property
    def client(self) -> Client:
        return self.project.client

    @property
    def has_submitted_feedback(self) -> bool:
        """האם כבר הוגש משוב על המופע הזה."""
        from apps.feedback.models import FeedbackResponse, ResponseStatus

        return FeedbackResponse.objects.filter(
            enrollment__training=self
        ).exclude(status=ResponseStatus.DRAFT).exists()

    # סוג ההדרכה והמיקום נקבעים ברמת הפרויקט. אימון אינו מחזיק עותק
    # משלו, כדי שלא ייווצר מצב ששני המקומות אומרים דברים שונים.

    @property
    def training_type(self):
        return self.project.training_type

    @property
    def location(self) -> str:
        return self.project.location

    @property
    def vehicle_display(self) -> str:
        """כל סוגי הרכב שבאימון, כשורה אחת למסמכים."""
        return ", ".join(vehicle.name for vehicle in self.vehicles.all())

    @property
    def date_range_display(self) -> str:
        """«16-17.8.2026» או «25.8.2026», בפורמט שמופיע בסיכומים היום."""
        if not self.start_date:
            return ""
        if not self.end_date or self.end_date == self.start_date:
            # לא strftime: הסימון להסרת אפס מוביל אינו נתמך בכל מערכת הפעלה
            return f"{self.start_date.day}.{self.start_date.month}.{self.start_date.year}"
        if (self.start_date.year, self.start_date.month) == (self.end_date.year, self.end_date.month):
            return f"{self.start_date.day}-{self.end_date.day}.{self.end_date.month}.{self.end_date.year}"
        return f"{self.start_date.day}.{self.start_date.month} - {self.end_date.day}.{self.end_date.month}.{self.end_date.year}"

    @property
    def trainee_count(self) -> int:
        return self.enrollments.count()

    @property
    def instructor_count(self) -> int:
        return self.assignments.count()


class TrainingDay(TimeStampedModel):
    """
    יום בתוך אימון. שדה הסילבוס הוא מה שנכנס לסיכום תחת
    «לו״ז עקרוני ותכנים שבוצעו — יום N».
    """

    training = models.ForeignKey(
        Training, verbose_name="אימון", on_delete=models.CASCADE, related_name="days"
    )
    day_number = models.PositiveIntegerField("יום מספר", default=1)
    date = models.DateField("תאריך", null=True, blank=True)
    syllabus = models.TextField(
        "לו״ז ותכנים שבוצעו",
        blank=True,
        help_text="שורה לכל נושא. הטקסט הזה נכנס כמו שהוא לסיכום האימון.",
    )

    class Meta:
        verbose_name = "יום אימון"
        verbose_name_plural = "ימי אימון"
        ordering = ["training", "day_number"]
        unique_together = [("training", "day_number")]

    def __str__(self) -> str:
        return f"{self.training.name} · יום {self.day_number}"


class TrainingAssignment(TimeStampedModel):
    """
    שיבוץ מדריך לאימון. תשובה 8.3 — אין כללי חסימה: השיבוץ נסגר טלפונית
    מול המדריך, והרישום כאן הוא לניהול פנימי בלבד.
    """

    training = models.ForeignKey(
        Training, verbose_name="אימון", on_delete=models.CASCADE, related_name="assignments"
    )
    instructor = models.ForeignKey(
        Instructor, verbose_name="מדריך", on_delete=models.PROTECT, related_name="assignments"
    )
    is_head = models.BooleanField(
        "מדריך ראשי",
        default=False,
        help_text="המדריך הראשי הוא מי שרואה את ריכוז המשובים וכותב את הסיכום.",
    )
    notified_at = models.DateTimeField("הודעת שיבוץ נשלחה", null=True, blank=True)
    reminder_sent_at = models.DateTimeField("תזכורת נשלחה", null=True, blank=True)
    notes = models.TextField("הערות", blank=True)

    class Meta:
        verbose_name = "שיבוץ מדריך"
        verbose_name_plural = "שיבוצי מדריכים"
        unique_together = [("training", "instructor")]
        ordering = ["-is_head", "instructor__full_name"]

    def __str__(self) -> str:
        suffix = " (ראשי)" if self.is_head else ""
        return f"{self.instructor.full_name} · {self.training.name}{suffix}"


class WorkDayType(models.TextChoices):
    """תשובה 3.8 — יום הדרכה או יום השתלמות; השתלמות אינה בכל אימון."""

    TRAINING = "training", "יום הדרכה"
    DEVELOPMENT = "development", "יום השתלמות"
    TRAVEL = "travel", "יום נסיעה/טיסה"


class WorkDay(TimeStampedModel):
    """
    יום עבודה של מדריך — הבסיס לדוח «כמות הדרכות פר מדריך» לחישוב שכר
    (תשובות 2.6, 9.1).
    """

    instructor = models.ForeignKey(
        Instructor, verbose_name="מדריך", on_delete=models.CASCADE, related_name="work_days"
    )
    training = models.ForeignKey(
        Training,
        verbose_name="אימון",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="work_days",
    )
    date = models.DateField("תאריך", default=timezone.localdate)
    day_type = models.CharField(
        "סוג יום", max_length=20, choices=WorkDayType.choices, default=WorkDayType.TRAINING
    )
    counts_for_pay = models.BooleanField("נספר לתשלום", default=True)
    notes = models.CharField("הערה", max_length=200, blank=True)

    class Meta:
        verbose_name = "יום עבודה"
        verbose_name_plural = "ימי עבודה"
        ordering = ["-date"]

    def __str__(self) -> str:
        return f"{self.instructor.full_name} · {self.date:%d/%m/%Y} · {self.get_day_type_display()}"


# ---------------------------------------------------------------- חניכים

class Trainee(SoftDeleteModel, TimeStampedModel):
    """
    תשובה 4.4 — החניך הוא ישות שקיימת לאורך זמן, כדי שאפשר יהיה לראות
    את ההיסטוריה שלו בין אימונים.
    תשובה 4.3 — בחו״ל השם הוא המזהה.
    תשובה 11.3 — על אזרחים זרים נשמרים שם ומדינה בלבד.
    """

    full_name = models.CharField("שם מלא", max_length=140)
    organization = models.CharField("יחידה / ארגון", max_length=160, blank=True)
    phone = models.CharField("טלפון", max_length=40, blank=True)

    # נדרש רק כדי שהתעודה תיכתב בלשון הנכונה («ביצע» מול «ביצעה»).
    # לא חובה — בלי זה תשמש הלשון שבתבנית.
    gender = models.CharField(
        "לשון פנייה בתעודה",
        max_length=10,
        blank=True,
        choices=[("male", "לשון זכר"), ("female", "לשון נקבה")],
        help_text="משפיע רק על ניסוח התעודה. אפשר להשאיר ריק.",
    )
    prior_certifications = models.TextField("הסמכות קודמות", blank=True)
    country = models.CharField("מדינה", max_length=80, default="ישראל", blank=True)
    notes = models.TextField("הערות", blank=True)

    class Meta:
        verbose_name = "חניך"
        verbose_name_plural = "חניכים"
        ordering = ["full_name"]
        indexes = [models.Index(fields=["full_name"])]

    def __str__(self) -> str:
        if self.organization:
            return f"{self.full_name} ({self.organization})"
        return self.full_name


class Enrollment(TimeStampedModel):
    """שיוך חניך לאימון."""

    training = models.ForeignKey(
        Training, verbose_name="אימון", on_delete=models.CASCADE, related_name="enrollments"
    )
    trainee = models.ForeignKey(
        Trainee, verbose_name="חניך", on_delete=models.PROTECT, related_name="enrollments"
    )
    serial = models.PositiveIntegerField(
        "מס״ד", null=True, blank=True, help_text="הסדר שבו החניך מופיע בטבלאות ובדוחות."
    )
    exam_score = models.PositiveIntegerField(
        "ציון מבחן", null=True, blank=True,
        help_text="נכנס לטבלת «ציוני מבחנים» בסיכום ולשורת «מבחן עיוני מסכם» במשוב.",
    )
    certificate_issued_at = models.DateTimeField("תעודה הונפקה", null=True, blank=True)
    added_via_link = models.BooleanField(
        "נוסף על ידי המדריך", default=False,
        help_text="החניך הוזן מתוך קישור המשוב ולא על ידי מרכז התפעול.",
    )
    notes = models.TextField("הערות", blank=True)

    class Meta:
        verbose_name = "שיוך חניך לאימון"
        verbose_name_plural = "חניכים באימון"
        unique_together = [("training", "trainee")]
        ordering = ["serial", "trainee__full_name"]

    def __str__(self) -> str:
        return f"{self.trainee.full_name} · {self.training.name}"
