"""
נתוני הדגמה — אימון אחד מלא, כדי שאפשר יהיה לראות את המערכת עובדת מיד.

מבוסס על סיכום אמיתי (רשות העתיקות, 25-26.8.2026). כל מה שנוצר כאן מסומן
בקידומת «[הדגמה]» כדי שיהיה קל למחוק אחר כך.

הרצה:  python manage.py seed_demo
מחיקה: python manage.py seed_demo --clear
"""

from datetime import date

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.feedback.models import Criterion, FeedbackAssignment, FeedbackForm
from apps.training.models import (
    Client,
    Course,
    Enrollment,
    Instructor,
    Project,
    Trainee,
    Training,
    TrainingAssignment,
    TrainingDay,
    TrainingType,
    Vehicle,
)

PREFIX = "[הדגמה] "

TRAINEES = [
    ("שמואל פלהיימר", "רשות העתיקות"),
    ("חיים כהן", "רשות העתיקות"),
    ("תומר קדמי", "רשות העתיקות"),
    ("בן טבע", "רשות העתיקות"),
]

DAY_1 = """שיחת פתיחה – היכרות ותאום ציפיות, בטיחות.
שיעור עיוני – מאפייני הרכב והשפעתם על הנהיגה.
בדיקות מקדימות לנהיגה – בדיקות תקינות לרכב והדרכה על הציוד המזווד בו.
ישיבה נכונה, כיוון מראות ואחיזת הגה.
נהיגה בכביש מהיר – מיקום נכון בכביש, אפיון סכנות, צפי ותכנון.
שיעור מערכות בטיחות: ABS + ESP.
תרגול מגרש – מצבי קיצון: בלימת חירום, בלימה והתחמקות ממכשול."""

DAY_2 = """שיחת פתיחה – ריענון הידע מהיום הקודם.
שיעור נהיגה בכביש מפותל – הקו הנכון בסיבוב, התאמת מהירות, בלימת מנוע.
שיעור שטח: זויות ברכב, מצבי תיבת העברה, סוגי צמיגים, לחצי אוויר.
תרגול נהיגת שטח – צפי ותכנון, קריאת שטח ובחירת נתיב, מעבר מכשולים.
טיפוס עליה תלולה וירידה, שימוש במצב 4x4 Low, בטיחות.
סיכום אימון."""


class Command(BaseCommand):
    help = "יוצר אימון הדגמה מלא (בטוח להרצה חוזרת)"

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="מוחק את נתוני ההדגמה")

    @transaction.atomic
    def handle(self, *args, **options):
        if options["clear"]:
            return self._clear()

        client, _ = Client.objects.get_or_create(
            name=f"{PREFIX}רשות העתיקות",
            defaults={"contact_name": "איש קשר לדוגמה", "country": "ישראל"},
        )

        ttype = TrainingType.objects.filter(name="משולב שטח וכביש").first() \
            or TrainingType.objects.first()

        project, _ = Project.objects.get_or_create(
            name=f"{PREFIX}הדרכת נהיגה רכב ממוגן",
            client=client,
            defaults={
                "training_type": ttype,
                "location": "מכללת תע״ש",
                "status": "in_progress",
            },
        )

        # שם האימון יושב במאגר, כי אותו מחזור חוזר בתאריכים נוספים
        course, _ = Course.objects.get_or_create(name=f"{PREFIX}מחזור אוגוסט")
        training, _ = Training.objects.get_or_create(
            project=project,
            course=course,
            start_date=date(2026, 8, 25),
            defaults={
                "end_date": date(2026, 8, 26),
                "expected_trainees": 4,
            },
        )
        vehicle = Vehicle.objects.filter(
            name="טויוטה היילקס ממוגן - פלסן רא״ם"
        ).first()
        if vehicle:
            training.vehicles.add(vehicle)

        for number, (day_date, syllabus) in enumerate(
            [(date(2026, 8, 25), DAY_1), (date(2026, 8, 26), DAY_2)], start=1
        ):
            TrainingDay.objects.get_or_create(
                training=training, day_number=number,
                defaults={"date": day_date, "syllabus": syllabus},
            )

        instructor, _ = Instructor.objects.get_or_create(
            full_name=f"{PREFIX}מדריך לדוגמה",
            defaults={
                "email": "instructor.demo@example.com",
                "employment_type": "invoice",
                "completed_instructor_course": True,
            },
        )
        TrainingAssignment.objects.get_or_create(
            training=training, instructor=instructor, defaults={"is_head": True}
        )

        for index, (name, org) in enumerate(TRAINEES, start=1):
            trainee, _ = Trainee.objects.get_or_create(
                full_name=f"{PREFIX}{name}", defaults={"organization": org}
            )
            Enrollment.objects.get_or_create(
                training=training, trainee=trainee, defaults={"serial": index}
            )

        form, created = FeedbackForm.objects.get_or_create(
            training=training,
            defaults={"include_exam_score": True},
        )
        if created or not form.items.exists():
            relevant = Criterion.objects.filter(is_active=True).order_by("order")[:5]
            for order, criterion in enumerate(relevant, start=1):
                form.add_criterion(criterion, order=order)

        assignment, _ = FeedbackAssignment.objects.get_or_create(
            form=form, instructor=instructor
        )

        self.stdout.write(self.style.SUCCESS("נתוני הדגמה נוצרו."))
        self.stdout.write("")
        self.stdout.write("קישור מילוי המשוב של המדריך (כמו שהוא היה מגיע במייל):")
        self.stdout.write(self.style.HTTP_INFO(f"  {assignment.url}"))

    def _clear(self):
        counts = []
        # מחיקת הפרויקט גוררת את האימונים, ואיתם את תבניות המשוב.
        # שם האימון נמחק אחרון, כי המופעים מגינים עליו.
        for model in (Training, Project, Course):
            deleted = 0
            for obj in model.objects.filter(name__startswith=PREFIX):
                obj.delete()
                deleted += 1
            counts.append(f"{model._meta.verbose_name}: {deleted}")

        for model in (Trainee, Instructor, Client):
            qs = model.all_objects.filter(
                **{"full_name__startswith" if model is not Client else "name__startswith": PREFIX}
            )
            counts.append(f"{model._meta.verbose_name}: {qs.count()}")
            qs.delete()

        self.stdout.write(self.style.WARNING("נתוני ההדגמה נמחקו - " + "، ".join(counts)))
