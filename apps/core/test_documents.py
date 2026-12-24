"""
בדיקות למסמכים שיוצאים ללקוח — משוב וסיכום.

הרצה:  python manage.py test apps.core.test_documents
"""

from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.feedback.models import (
    Criterion,
    FeedbackAssignment,
    FeedbackForm,
    FeedbackResponse,
    NoteType,
    ResponseStatus,
)
from apps.summaries.models import TrainingSummary
from apps.training.models import (
    Client,
    Enrollment,
    Instructor,
    Project,
    Trainee,
    Training,
    TrainingAssignment,
    TrainingDay,
    Vehicle,
)

from .pdf import safe_filename

User = get_user_model()


class DocumentFixture(TestCase):
    """אימון אחד עם משוב מאושר וסיכום — הבסיס לכל הבדיקות כאן."""

    def setUp(self):
        self.staff = User.objects.create_superuser(
            # הדגל הפיננסי נדרש כאן כי הסריקה עוברת על כל מסך רשום,
            # והמסכים הפיננסיים חסומים בפני מי שאינו מסומן - גם מנהל-על.
            # החסימה עצמה נבדקת ב-apps.finance.
            username="reviewer", password="a-long-test-password", full_name="בקרה",
            can_manage_users=True, can_view_finance=True,
        )
        self.client.force_login(self.staff)

        self.criterion = Criterion.objects.create(
            title="נהיגת שטח",
            description="תפעול טכני, קריאת שטח, בחירת נתיב ומעבר מכשולים",
            order=1,
        )
        self.criterion_2 = Criterion.objects.create(
            title="בדיקות מקדימות לנהיגה",
            description="נוזלים תא מנוע, גלגלים, אורות",
            order=2,
        )

        client_obj = Client.objects.create(name="רשות לדוגמה")
        project = Project.objects.create(name="הדרכת נהיגה", client=client_obj)
        self.training = Training.objects.create(
            project=project,
            name="מחזור אוגוסט",
            start_date=date(2026, 8, 25),
            end_date=date(2026, 8, 26),
        )
        self.training.vehicles.add(
            Vehicle.objects.create(name="טויוטה היילקס ממוגן - פלסן רא״ם")
        )
        TrainingDay.objects.create(
            training=self.training, day_number=1, date=date(2026, 8, 25),
            syllabus="שיחת פתיחה\nשיעור עיוני\nתרגול מגרש",
        )
        TrainingDay.objects.create(
            training=self.training, day_number=2, date=date(2026, 8, 26),
            syllabus="שיעור שטח\nתרגול נהיגת שטח\nסיכום אימון",
        )

        self.instructor = Instructor.objects.create(full_name="ישראל ישראלי")
        TrainingAssignment.objects.create(
            training=self.training, instructor=self.instructor, is_head=True
        )

        self.trainee = Trainee.objects.create(
            full_name="ישראל ישראלי", organization="רשות לדוגמה"
        )
        self.enrollment = Enrollment.objects.create(
            training=self.training, trainee=self.trainee, serial=1, exam_score=90
        )

        # בלי כותרת: היא נבנית לבד משם האימון, וזה המצב הרגיל
        self.form = FeedbackForm.objects.create(
            training=self.training, include_exam_score=True,
        )
        self.item = self.form.add_criterion(self.criterion, order=1)
        self.item_2 = self.form.add_criterion(self.criterion_2, order=2)

        assignment = FeedbackAssignment.objects.create(
            form=self.form, instructor=self.instructor
        )
        self.response = FeedbackResponse.objects.create(
            assignment=assignment,
            enrollment=self.enrollment,
            status=ResponseStatus.APPROVED,
            exam_score=90,
        )
        self.response.ratings.create(
            form_criterion=self.item, score=4,
            comment="מהסס עם בחירת הנתיב לפעמים, סה״כ נזהר והתרחק מסכנות.",
        )
        self.response.ratings.create(
            form_criterion=self.item_2, score=5,
            comment="ביצע היטב את הבדיקות בצורה מעמיקה ומקצועית.",
        )
        self.response.notes.create(
            note_type=NoteType.IMPROVE, text="נדרש חיזוק בעולם השטח", order=0
        )
        self.response.notes.create(
            note_type=NoteType.IMPROVE, text="החלטיות בנהיגה - אין מקום להססנות", order=1
        )
        self.response.notes.create(
            note_type=NoteType.MAINTAIN, text="השתתפות ומעורבות מצוינת בשיעורים", order=0
        )
        self.response.notes.create(
            note_type=NoteType.MAINTAIN, text="קשוב מאוד למדריך ומיישם דגשים", order=1
        )

        self.summary = TrainingSummary.objects.create(
            training=self.training,
            title="סיכום הדרכת נהיגה רכב ממוגן",
            exceptional_events="ללא",
            instructor_summary="החניכים גילו מעורבות גבוהה.",
        )


class FeedbackDocumentTests(DocumentFixture):

    def test_preview_contains_every_part_of_the_word_layout(self):
        page = self.client.get(f"/docs/feedback/{self.response.pk}/")
        self.assertEqual(page.status_code, 200)
        body = page.content.decode()

        # כותרת ולקוח
        self.assertIn("מחזור אוגוסט", body)
        self.assertIn("רשות לדוגמה · משוב נהג", body)
        # פרטי אימון
        self.assertIn("ישראל ישראלי", body)
        self.assertIn("ישראל ישראלי", body)
        self.assertIn("טויוטה היילקס ממוגן - פלסן רא״ם", body)
        self.assertIn("25-26.8.2026", body)
        # קריטריונים, דירוגים ופירוט
        self.assertIn("נהיגת שטח", body)
        self.assertIn("תפעול טכני, קריאת שטח", body)
        self.assertIn("מהסס עם בחירת הנתיב", body)
        # ציון מבחן
        self.assertIn("מבחן עיוני מסכם", body)
        self.assertIn("90", body)
        # דגשים
        self.assertIn("נדרש חיזוק בעולם השטח", body)
        self.assertIn("קשוב מאוד למדריך", body)

    def test_no_template_syntax_leaks_into_the_document(self):
        """
        הערה שנכתבה בתחביר של שורה אחת אך נפרסה לשתי שורות אינה נחשבת
        הערה, ונדפסה לתוך כל משוב מתחת ללוגו.
        """
        body = self.client.get(
            f"/docs/feedback/{self.response.pk}/"
        ).content.decode()

        for marker in ("{#", "#}", "{%", "%}", "{{", "}}"):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, body)

    def test_the_client_name_is_not_repeated_in_the_header(self):
        """
        הכותרת נבנית משם האימון והשורה השנייה מוסיפה את הלקוח, כך ששם
        הלקוח מופיע פעם אחת ולא פעמיים כמו קודם.
        """
        page = self.client.get(f"/docs/feedback/{self.response.pk}/")
        head = page.content.decode().split('<div class="doc-head">')[1].split("</div>")[0]

        self.assertIn("מחזור אוגוסט", head)

        body = page.content.decode()
        header_block = body.split('class="doc-head"')[1].split("<h2>")[0]
        self.assertEqual(header_block.count("רשות לדוגמה"), 1)

    def test_every_vehicle_of_the_training_is_listed(self):
        self.training.vehicles.add(Vehicle.objects.create(name="פורד רנג׳ר"))

        body = self.client.get(
            f"/docs/feedback/{self.response.pk}/"
        ).content.decode()

        self.assertIn("טויוטה היילקס ממוגן - פלסן רא״ם", body)
        self.assertIn("פורד רנג׳ר", body)

    def test_the_date_row_is_left_out_when_the_training_has_no_dates(self):
        self.training.start_date = None
        self.training.end_date = None
        self.training.save()

        body = self.client.get(
            f"/docs/feedback/{self.response.pk}/"
        ).content.decode()

        self.assertNotIn("תאריך אימון", body)

    def test_the_vehicle_row_is_left_out_when_none_are_chosen(self):
        self.training.vehicles.clear()

        body = self.client.get(
            f"/docs/feedback/{self.response.pk}/"
        ).content.decode()

        self.assertNotIn("סוג רכב", body)

    def test_exam_row_hidden_when_there_is_no_score(self):
        self.response.exam_score = None
        self.response.save()

        body = self.client.get(f"/docs/feedback/{self.response.pk}/").content.decode()

        self.assertNotIn("מבחן עיוני מסכם", body)

    def test_zero_exam_score_is_still_shown(self):
        """אפס הוא ציון תקף — הוא לא אמור להיעלם מהמסמך."""
        self.response.exam_score = 0
        self.response.save()

        body = self.client.get(f"/docs/feedback/{self.response.pk}/").content.decode()

        self.assertIn("מבחן עיוני מסכם", body)

    def test_anonymous_visitor_cannot_open_a_document(self):
        self.client.logout()
        page = self.client.get(f"/docs/feedback/{self.response.pk}/")
        self.assertIn(page.status_code, (302, 403))

    def test_viewing_a_document_is_written_to_the_audit_log(self):
        from .models import AuditLog

        self.client.get(f"/docs/feedback/{self.response.pk}/")

        entry = AuditLog.objects.filter(model_label="משוב").first()
        self.assertIsNotNone(entry)
        self.assertEqual(entry.actor, self.staff)


class SummaryDocumentTests(DocumentFixture):

    def test_preview_contains_every_part_of_the_word_layout(self):
        page = self.client.get(f"/docs/summary/{self.summary.pk}/")
        self.assertEqual(page.status_code, 200)
        body = page.content.decode()

        self.assertIn("סיכום הדרכת נהיגה רכב ממוגן", body)
        self.assertIn("רשות לדוגמה", body)
        self.assertIn("ישראל ישראלי", body)
        # סילבוס לפי ימים
        self.assertIn("שיעור עיוני", body)
        self.assertIn("תרגול נהיגת שטח", body)
        # אירועים חריגים וטבלת ציונים
        self.assertIn("ללא", body)
        self.assertIn("ציוני מבחנים", body)
        # החתימה הקבועה
        self.assertIn("מצפים לאימון הבא", body)

    def test_group_averages_appear_in_the_document(self):
        body = self.client.get(f"/docs/summary/{self.summary.pk}/").content.decode()

        self.assertIn("ממוצע קבוצתי לפי קריטריון", body)
        self.assertIn("4.0", body)   # הדירוג היחיד שניתן לקריטריון הזה
        self.assertIn("5.0", body)

    def test_averages_table_can_be_switched_off(self):
        self.summary.include_criteria_averages = False
        self.summary.save()

        body = self.client.get(f"/docs/summary/{self.summary.pk}/").content.decode()

        self.assertNotIn("ממוצע קבוצתי לפי קריטריון", body)


class PdfGenerationTests(DocumentFixture):
    """
    בדיקה שהמנוע באמת מפיק PDF. אם Chromium לא מותקן הבדיקה מדלגת,
    כדי שמערך הבדיקות לא ייפול על מחשב שעוד לא הריץ את ההתקנה.
    """

    def _skip_without_engine(self):
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
        except ImportError:
            self.skipTest("Playwright אינו מותקן")

    def test_feedback_pdf_is_a_real_pdf_file(self):
        self._skip_without_engine()

        page = self.client.get(f"/docs/feedback/{self.response.pk}/pdf/")

        self.assertEqual(page.status_code, 200)
        self.assertEqual(page["Content-Type"], "application/pdf")
        self.assertTrue(page.content.startswith(b"%PDF"))
        self.assertGreater(len(page.content), 5000)

    def test_summary_pdf_is_a_real_pdf_file(self):
        self._skip_without_engine()

        page = self.client.get(f"/docs/summary/{self.summary.pk}/pdf/")

        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.content.startswith(b"%PDF"))


class AdminRenderingTests(DocumentFixture):
    """
    מסכי הניהול עם נתונים אמיתיים בתוכם.

    בדיקת מסך ריק לא מספיקה: חלק מהתצוגות רצות רק כשיש רשומה עם תוכן,
    ושם בדיוק התגלו שגיאות.
    """

    def test_change_pages_render_for_records_with_content(self):
        pages = {
            "משוב": f"/admin/feedback/feedbackresponse/{self.response.pk}/change/",
            "סיכום": f"/admin/summaries/trainingsummary/{self.summary.pk}/change/",
            "תבנית משוב": f"/admin/feedback/feedbackform/{self.form.pk}/change/",
            "שיבוץ מילוי": f"/admin/feedback/feedbackassignment/"
                            f"{self.response.assignment.pk}/change/",
            "אימון": f"/admin/training/training/{self.training.pk}/change/",
            "פרויקט": f"/admin/training/project/{self.training.project.pk}/change/",
        }
        for label, url in pages.items():
            with self.subTest(page=label):
                self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_changelists_render_with_records_present(self):
        from django.contrib import admin

        for model in admin.site._registry:
            meta = model._meta
            url = f"/admin/{meta.app_label}/{meta.model_name}/"
            with self.subTest(model=meta.label):
                self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_the_link_sent_to_the_instructor_appears_in_the_admin(self):
        assignment = self.response.assignment
        page = self.client.get(
            f"/admin/feedback/feedbackassignment/{assignment.pk}/change/"
        )

        self.assertContains(page, assignment.token)


class LetterheadTests(DocumentFixture):
    """
    נייר המכתבים — לוגו בראש כל מסמך, ופרטי קשר בתחתיתו.
    הפרטים נשמרים במסד ולא בקוד, כדי שאפשר יהיה לשנות טלפון מהמערכת.
    """

    def setUp(self):
        super().setUp()
        # פרטי הקשר אינם ברירת מחדל בקוד - הם מוזנים מתוך המערכת,
        # ולכן הבדיקה מזינה אותם בעצמה.
        from .models import CompanyProfile

        profile = CompanyProfile.get()
        profile.contact_name = "Contact Name"
        profile.phone = "+972-50-000-0000"
        profile.email = "office@example.co.il"
        profile.website = "www.example.co.il"
        profile.save()

    def _feedback_body(self):
        return self.client.get(
            f"/docs/feedback/{self.response.pk}/"
        ).content.decode()

    def test_contact_details_appear_at_the_foot_of_the_document(self):
        body = self._feedback_body()

        self.assertIn("Contact Name", body)
        self.assertIn("+972-50-000-0000", body)
        self.assertIn("office@example.co.il", body)
        self.assertIn("www.example.co.il", body)

    def test_the_logo_appears_at_the_head(self):
        body = self._feedback_body()

        self.assertIn("brand/kollis-logo.svg", body)

    def test_the_same_letterhead_is_on_the_summary(self):
        body = self.client.get(
            f"/docs/summary/{self.summary.pk}/"
        ).content.decode()

        self.assertIn("office@example.co.il", body)
        self.assertIn("brand/kollis-logo.svg", body)

    def test_editing_the_details_changes_every_document(self):
        from .models import CompanyProfile

        profile = CompanyProfile.get()
        profile.phone = "+972-50-111-2222"
        profile.contact_name = "שם אחר"
        profile.save()

        body = self._feedback_body()

        self.assertIn("+972-50-111-2222", body)
        self.assertIn("שם אחר", body)
        self.assertNotIn("+972-50-000-0000", body)

    def test_an_empty_field_is_left_out_rather_than_printed_blank(self):
        from .models import CompanyProfile

        profile = CompanyProfile.get()
        profile.website = ""
        profile.save()

        body = self._feedback_body()

        self.assertNotIn("www.example.co.il", body)
        self.assertIn("office@example.co.il", body)

    def test_the_watermark_is_shown_by_default(self):
        # השם מופיע גם בגיליון העיצוב, ולכן נבדקת התגית עצמה
        self.assertIn('<body class="with-mark"', self._feedback_body())

    def test_the_watermark_can_be_switched_off(self):
        from .models import CompanyProfile

        profile = CompanyProfile.get()
        profile.show_watermark = False
        profile.save()

        body = self._feedback_body()

        self.assertNotIn('<body class="with-mark"', body)

    def test_only_one_letterhead_record_can_exist(self):
        from .models import CompanyProfile

        CompanyProfile.get()
        CompanyProfile.objects.create(legal_name="ניסיון לשנייה")

        self.assertEqual(CompanyProfile.objects.count(), 1)
        self.assertEqual(CompanyProfile.get().legal_name, "ניסיון לשנייה")

    def test_the_letterhead_cannot_be_deleted(self):
        from .models import CompanyProfile

        profile = CompanyProfile.get()
        profile.delete()

        self.assertEqual(CompanyProfile.objects.count(), 1)


class SendLinkTests(DocumentFixture):
    """כפתורי השליחה למדריך — וואטסאפ ומייל, בלי הגדרת שרת."""

    def setUp(self):
        super().setUp()
        self.assignment = self.response.assignment
        self.url = f"/admin/feedback/feedbackassignment/{self.assignment.pk}/change/"

    def test_whatsapp_and_email_buttons_appear(self):
        self.instructor.phone = "050-123-4567"
        self.instructor.email = "guide@example.com"
        self.instructor.save()

        body = self.client.get(self.url).content.decode()

        self.assertIn("https://wa.me/972501234567", body)
        self.assertIn("mailto:guide%40example.com", body)

    def test_message_carries_the_personal_link(self):
        body = self.client.get(self.url).content.decode()

        self.assertIn(self.assignment.token, body)

    def test_instructor_without_contact_details_still_gets_a_copyable_link(self):
        self.instructor.phone = ""
        self.instructor.email = ""
        self.instructor.save()

        page = self.client.get(self.url)

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "אפשר להעתיק את הקישור ידנית")
        self.assertContains(page, self.assignment.token)

    def test_revoked_assignment_page_still_renders(self):
        """מסך של קישור מבוטל חייב להיטען, לא לקרוס."""
        self.assignment.is_revoked = True
        self.assignment.save()

        page = self.client.get(self.url)

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "הקישור אינו בתוקף")


class PhoneNormalisationTests(TestCase):
    """המרת טלפון ישראלי לפורמט שוואטסאפ דורש."""

    def test_local_format(self):
        from .admin_utils import israeli_phone_to_international as convert

        self.assertEqual(convert("0501234567"), "972501234567")
        self.assertEqual(convert("050-123-4567"), "972501234567")
        self.assertEqual(convert("050 123 4567"), "972501234567")

    def test_already_international(self):
        from .admin_utils import israeli_phone_to_international as convert

        self.assertEqual(convert("+972501234567"), "972501234567")
        self.assertEqual(convert("972501234567"), "972501234567")

    def test_empty_or_nonsense_returns_nothing(self):
        from .admin_utils import israeli_phone_to_international as convert

        self.assertEqual(convert(""), "")
        self.assertEqual(convert("אין טלפון"), "")


class AdminEscapingTests(DocumentFixture):
    """
    טקסט שמדריך כותב מגיע דרך קישור ציבורי בלי חשבון. הוא חייב לעבור
    בריחה לפני שהוא מוצג במסכי הניהול, אחרת אפשר להזריק דרכו קוד.
    """

    PAYLOAD = '<script>alert("xss")</script>'

    def test_instructor_note_is_escaped_in_the_summary_screen(self):
        note = self.response.notes.first()
        note.text = self.PAYLOAD
        note.save()

        page = self.client.get(
            f"/admin/summaries/trainingsummary/{self.summary.pk}/change/"
        )

        self.assertEqual(page.status_code, 200)
        self.assertNotIn("<script>alert", page.content.decode())
        self.assertContains(page, "&lt;script&gt;")

    def test_criterion_title_is_escaped_in_the_averages_table(self):
        self.item.title_snapshot = self.PAYLOAD
        self.item.save()

        page = self.client.get(
            f"/admin/summaries/trainingsummary/{self.summary.pk}/change/"
        )

        self.assertEqual(page.status_code, 200)
        self.assertNotIn("<script>alert", page.content.decode())

    def test_missing_field_list_is_escaped(self):
        self.item.title_snapshot = self.PAYLOAD
        self.item.save()
        self.response.ratings.update(score=None)

        page = self.client.get(
            f"/admin/feedback/feedbackresponse/{self.response.pk}/change/"
        )

        self.assertEqual(page.status_code, 200)
        self.assertNotIn("<script>alert", page.content.decode())


class MultiPageLetterheadTests(DocumentFixture):
    """
    נייר המכתבים חייב לחזור בכל עמוד.

    זה נשבר פעם אחת: הכותרות הוגדרו position:fixed, מנוע ההדפסה צייר
    אותן פעם אחת בלבד, והעמוד השני יצא כמעט ריק. בתצוגה במסך זה נראה
    תקין לגמרי, ולכן רק בדיקה על ה-PDF עצמו תופסת את זה.
    """

    def setUp(self):
        super().setUp()
        from .models import CompanyProfile

        profile = CompanyProfile.get()
        profile.contact_name = "Contact Name"
        profile.phone = "+972-50-000-0000"
        profile.email = "office@example.co.il"
        profile.save()

        # מספיק תוכן כדי לחצות עמודים
        long_comment = "פירוט מילולי ארוך במיוחד. " * 25
        for number in range(3, 16):
            criterion = Criterion.objects.create(title=f"קריטריון {number}", order=number)
            item = self.form.add_criterion(criterion, order=number)
            self.response.ratings.create(
                form_criterion=item, score=4, comment=long_comment
            )

    def _pdf_pages(self, url):
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
        except ImportError:
            self.skipTest("Playwright אינו מותקן")
        try:
            from pypdf import PdfReader
        except ImportError:
            self.skipTest("pypdf אינו מותקן")

        import io

        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        reader = PdfReader(io.BytesIO(page.content))
        return [(p.extract_text() or "") for p in reader.pages]

    def test_the_document_really_spans_more_than_one_page(self):
        pages = self._pdf_pages(f"/docs/feedback/{self.response.pk}/pdf/")

        self.assertGreater(len(pages), 1)

    def test_the_contact_footer_appears_on_every_page(self):
        pages = self._pdf_pages(f"/docs/feedback/{self.response.pk}/pdf/")

        for number, text in enumerate(pages, start=1):
            with self.subTest(page=number):
                self.assertIn("office@example.co.il", text)
                self.assertIn("Contact Name", text)

    def test_both_kinds_of_notes_stay_on_the_same_page(self):
        """
        הדגשים לשיפור ולשימור נקראים יחד, ולכן הם עוברים לעמוד הבא
        כמקשה אחת ולא נחתכים באמצע.

        חילוץ הטקסט מ-PDF מחזיר את המילים בסדר הפוך ועם רווח כפול,
        ולכן זה מה שמחפשים כאן.
        """
        for extra in range(0, 9, 2):
            with self.subTest(extra_rows=extra):
                for number in range(extra):
                    criterion = Criterion.objects.create(
                        title=f"קריטריון נוסף {extra}-{number}", order=90 + number
                    )
                    item = self.form.add_criterion(criterion, order=90 + number)
                    self.response.ratings.create(form_criterion=item, score=4)

                pages = self._pdf_pages(f"/docs/feedback/{self.response.pk}/pdf/")

                def page_of(needle):
                    return next(
                        (n for n, text in enumerate(pages, 1) if needle in text), None
                    )

                improve, maintain = page_of("לשיפור  דגשים"), page_of("לשימור  דגשים")
                self.assertIsNotNone(improve, "כותרת הדגשים לשיפור לא נמצאה")
                self.assertEqual(improve, maintain)

    def test_no_page_is_left_empty(self):
        """עמוד עם כותרות בלבד ובלי תוכן הוא הסימן של התקלה הקודמת."""
        pages = self._pdf_pages(f"/docs/feedback/{self.response.pk}/pdf/")

        for number, text in enumerate(pages, start=1):
            stripped = text.replace("office@example.co.il", "").replace("Contact Name", "")
            stripped = stripped.replace("www.example.co.il", "")
            with self.subTest(page=number):
                self.assertGreater(len(stripped.strip()), 40)


class FilenameTests(TestCase):
    """שמות הקבצים נגזרים משמות בעברית — הם חייבים לצאת תקינים."""

    def test_hebrew_names_survive(self):
        self.assertEqual(
            safe_filename("משוב", "ישראל ישראלי"), "משוב - ישראל ישראלי"
        )

    def test_path_characters_are_stripped(self):
        name = safe_filename("סיכום", "רכבת/ישראל", "..\\etc")
        self.assertNotIn("/", name)
        self.assertNotIn("\\", name)
        self.assertNotIn("..", name)

    def test_empty_input_still_produces_a_name(self):
        self.assertEqual(safe_filename("", "   "), "document")


class BulkFeedbackDownloadTests(DocumentFixture):
    """
    סימון כמה משובים ברשימה והורדתם בפעם אחת.

    הדרישה: כל משוב יורד כקובץ בפני עצמו ולא כמסמך אחד מחובר. הדפדפן
    אינו מוריד עשרות קבצים בלחיצה אחת, ולכן הם יורדים כחבילה שבתוכה
    קובץ PDF לכל חניך.
    """

    URL = "/admin/feedback/feedbackresponse/"

    def setUp(self):
        super().setUp()
        self.extra = []
        for name in ["משה לוי", "דוד מזרחי"]:
            trainee = Trainee.objects.create(full_name=name)
            enrollment = Enrollment.objects.create(
                training=self.training, trainee=trainee, serial=len(self.extra) + 2
            )
            response = FeedbackResponse.objects.create(
                assignment=self.response.assignment,
                enrollment=enrollment,
                status=ResponseStatus.APPROVED,
            )
            response.ratings.create(form_criterion=self.item, score=4)
            self.extra.append(response)

    def _skip_without_engine(self):
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
        except ImportError:
            self.skipTest("Playwright אינו מותקן")

    def _download(self, responses):
        return self.client.post(
            self.URL,
            {
                "action": "download_pdf_selected",
                "_selected_action": [str(r.pk) for r in responses],
            },
        )

    def _bundle(self, page):
        import io
        import zipfile

        return zipfile.ZipFile(io.BytesIO(page.content))

    def test_the_action_appears_on_the_list_screen(self):
        body = self.client.get(self.URL).content.decode()

        self.assertIn("download_pdf_selected", body)
        self.assertIn("קובץ PDF נפרד לכל אחד", body)

    def test_each_feedback_is_a_file_of_its_own(self):
        self._skip_without_engine()

        chosen = [self.response] + self.extra
        page = self._download(chosen)

        self.assertEqual(page["Content-Type"], "application/zip")
        bundle = self._bundle(page)
        self.assertEqual(len(bundle.namelist()), len(chosen))
        for name in bundle.namelist():
            with self.subTest(file=name):
                self.assertTrue(name.endswith(".pdf"))
                self.assertTrue(bundle.read(name).startswith(b"%PDF"))

    def test_the_file_name_says_whose_feedback_it_is(self):
        self._skip_without_engine()

        bundle = self._bundle(self._download([self.response] + self.extra))

        names = " | ".join(bundle.namelist())
        self.assertIn("ישראל ישראלי", names)
        self.assertIn("משה לוי", names)
        self.assertIn("דוד מזרחי", names)

    def test_two_trainees_with_the_same_name_do_not_overwrite_each_other(self):
        self._skip_without_engine()

        twin = Trainee.objects.create(full_name="ישראל ישראלי")
        enrollment = Enrollment.objects.create(
            training=self.training, trainee=twin, serial=9
        )
        second = FeedbackResponse.objects.create(
            assignment=self.response.assignment, enrollment=enrollment,
            status=ResponseStatus.APPROVED,
        )

        bundle = self._bundle(self._download([self.response, second]))

        self.assertEqual(len(bundle.namelist()), 2)
        self.assertEqual(len(set(bundle.namelist())), 2)

    def test_a_single_selected_feedback_still_works(self):
        self._skip_without_engine()

        bundle = self._bundle(self._download([self.response]))

        self.assertEqual(len(bundle.namelist()), 1)

    def test_the_download_is_written_to_the_audit_log(self):
        self._skip_without_engine()
        from .models import AuditLog

        before = AuditLog.objects.count()

        self._download([self.response] + self.extra)

        self.assertEqual(AuditLog.objects.count(), before + 3)

    def test_too_many_at_once_stops_with_an_explanation(self):
        """עדיף להיעצר עם הסבר מאשר שהשרת ינתק את הבקשה באמצע."""
        from apps.core.views import BUNDLE_LIMIT

        many = [self.response]
        for number in range(BUNDLE_LIMIT):
            trainee = Trainee.objects.create(full_name=f"חניך {number}")
            enrollment = Enrollment.objects.create(
                training=self.training, trainee=trainee, serial=100 + number
            )
            many.append(
                FeedbackResponse.objects.create(
                    assignment=self.response.assignment, enrollment=enrollment
                )
            )

        page = self._download(many)

        self.assertEqual(page.status_code, 302)      # חזרה לרשימה עם הודעה
        message = str(list(page.wsgi_request._messages)[0])
        self.assertIn(str(BUNDLE_LIMIT), message)
