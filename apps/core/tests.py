"""
בדיקות למסכי הניהול ולהרשאות.

הרצה:  python manage.py test
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.feedback.models import Criterion
from apps.training.models import Client, Instructor, Project, Training

User = get_user_model()


class AdminScreensTests(TestCase):
    """כל מסך ניהול חייב להיטען — זו הרשת שתופסת שגיאות הגדרה."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="tester", password="a-long-test-password", full_name="בודק"
        )
        self.client.force_login(self.admin)

    def test_admin_index_loads(self):
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_every_registered_changelist_loads(self):
        from django.contrib import admin

        for model, _ in admin.site._registry.items():
            meta = model._meta
            url = f"/admin/{meta.app_label}/{meta.model_name}/"
            with self.subTest(model=meta.label):
                self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_every_add_form_loads(self):
        from django.contrib import admin

        for model, model_admin in admin.site._registry.items():
            if not model_admin.has_add_permission(self._request()):
                continue
            meta = model._meta
            url = f"/admin/{meta.app_label}/{meta.model_name}/add/"
            with self.subTest(model=meta.label):
                self.assertEqual(self.client.get(url).status_code, 200, url)

    def _request(self):
        from django.test import RequestFactory

        request = RequestFactory().get("/admin/")
        request.user = self.admin
        return request

    def test_criterion_can_be_created_from_the_admin(self):
        response = self.client.post(
            "/admin/feedback/criterion/add/",
            {
                "title": "קריטריון שנוסף מהממשק",
                "description": "משפט מפרט",
                "category": "בטיחות",
                "order": "10",
                "is_active": "on",
                "training_types": [],
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            Criterion.objects.filter(title="קריטריון שנוסף מהממשק").exists()
        )


class RateVisibilityTests(TestCase):
    """תשובה 2.4 — תעריף מדריך גלוי רק למי שהוסמך במפורש."""

    def setUp(self):
        self.instructor = Instructor.objects.create(full_name="מדריך", day_rate=1500)

    def _fields_for(self, user):
        from django.contrib import admin
        from django.test import RequestFactory

        request = RequestFactory().get("/admin/")
        request.user = user
        model_admin = admin.site._registry[Instructor]
        fieldsets = model_admin.get_fieldsets(request, self.instructor)
        fields = []
        for _, options in fieldsets:
            fields.extend(options.get("fields", []))
        return fields

    def test_rate_hidden_from_user_without_permission(self):
        user = User.objects.create_user(
            username="ops", password="a-long-test-password",
            is_staff=True, can_view_rates=False,
        )
        self.assertNotIn("day_rate", self._fields_for(user))

    def test_rate_visible_to_authorised_user(self):
        user = User.objects.create_user(
            username="finance", password="a-long-test-password",
            is_staff=True, can_view_rates=True,
        )
        self.assertIn("day_rate", self._fields_for(user))


class SoftDeleteTests(TestCase):
    """תשובה 11.4 — «לא למחוק שום דבר»: מחיקה מסמנת ולא מוחקת."""

    def test_soft_deleted_record_is_hidden_but_kept(self):
        client = Client.objects.create(name="לקוח לבדיקה")
        client_id = client.pk

        client.soft_delete()

        self.assertFalse(Client.objects.filter(pk=client_id).exists())
        self.assertTrue(Client.all_objects.filter(pk=client_id).exists())

    def test_soft_deleted_record_can_be_restored(self):
        client = Client.objects.create(name="לקוח לבדיקה")
        client.soft_delete()

        Client.all_objects.get(pk=client.pk).restore()

        self.assertTrue(Client.objects.filter(pk=client.pk).exists())


class ProjectCompletenessTests(TestCase):
    """תשובה 3.3 — רק שם ולקוח חובה; השאר מסומן כחסר ולא חוסם."""

    def test_project_is_created_with_only_name_and_client(self):
        client = Client.objects.create(name="רכבת ישראל")
        project = Project.objects.create(name="הכשרת נהגים", client=client)

        self.assertIsNotNone(project.pk)
        self.assertIn("סוג הדרכה", project.missing_fields())
        self.assertIn("תאריך התחלה", project.missing_fields())

    def test_completed_project_reports_nothing_missing(self):
        from datetime import date

        from apps.training.models import TrainingType

        client = Client.objects.create(name="רכבת ישראל")
        project = Project.objects.create(
            name="הכשרת נהגים",
            client=client,
            training_type=TrainingType.objects.create(name="נהיגת כביש"),
            start_date=date(2026, 9, 1),
            location="מכללת תע״ש",
        )

        self.assertEqual(project.missing_fields(), [])


class TrainingHistoryTests(TestCase):
    """תשובה 4.4 — חניך הוא ישות שנשמרת בין אימונים."""

    def test_trainee_accumulates_history_across_trainings(self):
        from apps.training.models import Enrollment, Trainee

        trainee = Trainee.objects.create(full_name="חניך חוזר")
        client = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=client)

        for name in ["אימון 2025", "אימון 2026"]:
            training = Training.objects.create(project=project, name=name)
            Enrollment.objects.create(training=training, trainee=trainee)

        self.assertEqual(trainee.enrollments.count(), 2)
