"""
בדיקות לתעודות.

הרצה:  python manage.py test apps.certificates
"""

from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.training.models import Client, Enrollment, Project, Trainee, Training

from .models import CertificateTemplate, fill_placeholders
from .qr import qr_svg

User = get_user_model()


class CertificateFixture(TestCase):
    def setUp(self):
        self.staff = User.objects.create_superuser(
            username="issuer", password="a-long-test-password"
        )
        self.client.force_login(self.staff)

        self.template = CertificateTemplate.objects.create(
            name="תעודה סטנדרטית",
            is_default=True,
            intro_line="וזאת לתעודה כי -",
            body_template="ביצע בהצלחה {course}",
            body_template_female="ביצעה בהצלחה {course}",
            signatory_name="IDAN VOSCO",
        )

        client_obj = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=client_obj)
        self.training = Training.objects.create(
            project=project,
            name="מחזור אוגוסט",
            end_date=date(2026, 9, 2),
            certificate_course_name="רענון קיץ - נהיגה מתקדמת",
        )
        self.trainee = Trainee.objects.create(full_name="ישראל ישראלי")
        self.enrollment = Enrollment.objects.create(
            training=self.training, trainee=self.trainee, serial=1
        )


class CertificateContentTests(CertificateFixture):

    def test_the_certificate_carries_name_course_and_date(self):
        page = self.client.get(f"/docs/certificate/{self.enrollment.pk}/")

        self.assertEqual(page.status_code, 200)
        body = page.content.decode()
        self.assertIn("ישראל ישראלי", body)
        self.assertIn("וזאת לתעודה כי", body)
        self.assertIn("ביצע בהצלחה רענון קיץ - נהיגה מתקדמת", body)
        self.assertIn("2.9.2026", body)
        self.assertIn("IDAN VOSCO", body)

    def test_the_internal_training_name_is_not_printed(self):
        """על התעודה מופיע שם הקורס, לא שם האימון הפנימי."""
        body = self.client.get(
            f"/docs/certificate/{self.enrollment.pk}/"
        ).content.decode()

        self.assertNotIn("מחזור אוגוסט", body)

    def test_the_training_name_is_used_when_no_course_name_is_set(self):
        self.training.certificate_course_name = ""
        self.training.save()

        body = self.client.get(
            f"/docs/certificate/{self.enrollment.pk}/"
        ).content.decode()

        self.assertIn("ביצע בהצלחה מחזור אוגוסט", body)

    def test_feminine_wording_is_used_when_known(self):
        self.trainee.gender = "female"
        self.trainee.save()

        body = self.client.get(
            f"/docs/certificate/{self.enrollment.pk}/"
        ).content.decode()

        self.assertIn("ביצעה בהצלחה", body)

    def test_masculine_wording_is_the_fallback(self):
        self.trainee.gender = ""
        self.trainee.save()

        body = self.client.get(
            f"/docs/certificate/{self.enrollment.pk}/"
        ).content.decode()

        self.assertIn("ביצע בהצלחה", body)

    def test_editing_the_template_changes_the_certificate(self):
        self.template.intro_line = "ניתנת בזאת תעודה ל"
        self.template.body_template = "סיים את {course} מטעם {client}"
        self.template.signatory_name = "שם אחר"
        self.template.save()

        body = self.client.get(
            f"/docs/certificate/{self.enrollment.pk}/"
        ).content.decode()

        self.assertIn("ניתנת בזאת תעודה ל", body)
        self.assertIn("סיים את רענון קיץ - נהיגה מתקדמת מטעם ארגון לדוגמה", body)
        self.assertIn("שם אחר", body)

    def test_colours_come_from_the_template(self):
        self.template.background_color = "#123456"
        self.template.save()

        body = self.client.get(
            f"/docs/certificate/{self.enrollment.pk}/"
        ).content.decode()

        self.assertIn("#123456", body)

    def test_anonymous_visitors_cannot_open_a_certificate(self):
        self.client.logout()

        page = self.client.get(f"/docs/certificate/{self.enrollment.pk}/")

        self.assertIn(page.status_code, (302, 403))


class DefaultTemplateTests(CertificateFixture):

    def test_a_training_without_a_template_uses_the_default(self):
        self.assertIsNone(self.training.certificate_template)

        page = self.client.get(f"/docs/certificate/{self.enrollment.pk}/")

        self.assertEqual(page.status_code, 200)
        self.assertIn("IDAN VOSCO", page.content.decode())

    def test_a_training_can_use_its_own_template(self):
        special = CertificateTemplate.objects.create(
            name="תעודה מיוחדת", body_template="הוסמך ל{course}",
            signatory_name="חותם אחר",
        )
        self.training.certificate_template = special
        self.training.save()

        body = self.client.get(
            f"/docs/certificate/{self.enrollment.pk}/"
        ).content.decode()

        self.assertIn("חותם אחר", body)
        self.assertNotIn("IDAN VOSCO", body)

    def test_only_one_template_stays_the_default(self):
        second = CertificateTemplate.objects.create(name="שנייה", is_default=True)

        self.template.refresh_from_db()
        self.assertFalse(self.template.is_default)
        self.assertTrue(second.is_default)


class QrCodeTests(TestCase):

    def test_no_content_means_no_code(self):
        self.assertEqual(qr_svg(""), "")

    def test_a_code_is_produced_as_inline_svg(self):
        markup = qr_svg("https://kollis.co.il/verify/abc")

        self.assertTrue(markup.startswith("<svg"))
        self.assertNotIn("<?xml", markup)
        self.assertIn("mm", markup)


class PlaceholderTests(TestCase):

    def test_known_fields_are_replaced(self):
        result = fill_placeholders(
            "{trainee} סיים את {course}", {"trainee": "דנה", "course": "נהיגה"}
        )

        self.assertEqual(result, "דנה סיים את נהיגה")

    def test_an_unknown_field_is_left_alone_rather_than_crashing(self):
        result = fill_placeholders("שלום {לא_קיים}", {"trainee": "דנה"})

        self.assertEqual(result, "שלום {לא_קיים}")

    def test_a_missing_value_becomes_empty_text(self):
        result = fill_placeholders("קורס: {course}", {"course": None})

        self.assertEqual(result, "קורס: ")


class CertificatePdfTests(CertificateFixture):

    def test_the_pdf_is_produced_and_marks_the_issue_date(self):
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
        except ImportError:
            self.skipTest("Playwright אינו מותקן")

        page = self.client.get(f"/docs/certificate/{self.enrollment.pk}/pdf/")

        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.content.startswith(b"%PDF"))

        self.enrollment.refresh_from_db()
        self.assertIsNotNone(self.enrollment.certificate_issued_at)
