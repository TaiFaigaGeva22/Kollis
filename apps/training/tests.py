"""
בדיקות למופעים חוזרים של אותו אימון.

הרצה:  python manage.py test apps.training
"""

from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.feedback.models import (
    Criterion,
    FeedbackAssignment,
    FeedbackForm,
    FeedbackResponse,
    ResponseStatus,
)

from .models import Client, Course, Enrollment, Instructor, Project, Trainee, Training

User = get_user_model()


class CourseCatalogueTests(TestCase):
    """
    אותו שם אימון חוזר בכמה תאריכים. השם נשמר פעם אחת במאגר, וכל
    תאריך הוא מופע נפרד.
    """

    def setUp(self):
        self.customer = Client.objects.create(name="ארגון לדוגמה")
        self.project = Project.objects.create(name="נהיגה מתקדמת", client=self.customer)
        self.course = Course.objects.create(name="רענון קיץ")

    def test_the_same_name_can_be_used_for_several_dates(self):
        first = Training.objects.create(
            project=self.project, course=self.course, start_date=date(2026, 9, 7)
        )
        second = Training.objects.create(
            project=self.project, course=self.course, start_date=date(2026, 9, 8)
        )

        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(self.course.trainings.count(), 2)

    def test_the_text_name_is_copied_from_the_catalogue(self):
        training = Training.objects.create(project=self.project, course=self.course)

        self.assertEqual(training.name, "רענון קיץ")
        self.assertEqual(training.display_name, "רענון קיץ")

    def test_renaming_in_the_catalogue_reaches_new_occurrences(self):
        self.course.name = "רענון קיץ מתקדם"
        self.course.save()

        training = Training.objects.create(project=self.project, course=self.course)

        self.assertEqual(training.name, "רענון קיץ מתקדם")

    def test_the_date_is_part_of_how_an_occurrence_is_shown(self):
        """
        בלי התאריך שלושה מופעים של אותו שם נראים זהים בכל רשימת בחירה,
        וקל לבחור בטעות את הסבב הקודם.
        """
        training = Training.objects.create(
            project=self.project, course=self.course, start_date=date(2026, 9, 7)
        )

        label = str(training)

        self.assertIn("רענון קיץ", label)
        self.assertIn("7.9.2026", label)

    def test_a_single_day_occurrence_shows_one_date(self):
        training = Training.objects.create(
            project=self.project, course=self.course,
            start_date=date(2026, 9, 7), end_date=date(2026, 9, 7),
        )

        self.assertEqual(training.date_range_display, "7.9.2026")


class SeparateRoundsTests(TestCase):
    """
    התרחיש שדווח: אותו שם אימון בימים שונים, והמדריך של היום השני
    ראה גם את המשובים של היום הראשון.
    """

    def setUp(self):
        self.staff = User.objects.create_superuser(
            username="ops", password="a-long-test-password", can_manage_users=True,
        )
        self.client.force_login(self.staff)

        self.customer = Client.objects.create(name="ארגון לדוגמה")
        self.project = Project.objects.create(name="נהיגה מתקדמת", client=self.customer)
        self.course = Course.objects.create(name="רענון קיץ")
        self.criterion = Criterion.objects.create(title="נהיגת שטח")
        self.instructor = Instructor.objects.create(full_name="עידן ווסקו")

        self.monday = self._round_with_feedback(date(2026, 9, 7), ["חניך של יום ראשון"])

    def _round_with_feedback(self, when, trainee_names):
        training = Training.objects.create(
            project=self.project, course=self.course,
            start_date=when, expected_trainees=len(trainee_names),
        )
        form = FeedbackForm.objects.create(training=training)
        form.add_criterion(self.criterion, order=1)
        assignment = FeedbackAssignment.objects.create(
            form=form, instructor=self.instructor
        )
        for serial, name in enumerate(trainee_names, start=1):
            trainee = Trainee.objects.create(full_name=name)
            enrollment = Enrollment.objects.create(
                training=training, trainee=trainee, serial=serial
            )
            FeedbackResponse.objects.create(
                assignment=assignment, enrollment=enrollment,
                status=ResponseStatus.APPROVED,
            )
        return training

    def test_a_new_round_starts_with_no_trainees(self):
        tuesday = Training.objects.create(
            project=self.project, course=self.course, start_date=date(2026, 9, 8)
        )

        self.assertEqual(tuesday.enrollments.count(), 0)
        self.assertFalse(tuesday.has_submitted_feedback)

    def test_the_instructor_link_of_a_new_round_is_empty(self):
        """הקישור של הסבב החדש אינו מציג אף חניך מהסבב הקודם."""
        tuesday = Training.objects.create(
            project=self.project, course=self.course,
            start_date=date(2026, 9, 8), expected_trainees=2,
        )
        form = FeedbackForm.objects.create(training=tuesday)
        form.add_criterion(self.criterion, order=1)
        assignment = FeedbackAssignment.objects.create(
            form=form, instructor=self.instructor
        )

        body = self.client.get(f"/f/{assignment.token}/").content.decode()

        self.assertNotIn("חניך של יום ראשון", body)
        self.assertIn("חניך 1", body)
        self.assertIn("חניך 2", body)

    def test_the_earlier_round_keeps_its_own_feedback(self):
        Training.objects.create(
            project=self.project, course=self.course, start_date=date(2026, 9, 8)
        )

        self.assertEqual(self.monday.enrollments.count(), 1)
        self.assertTrue(self.monday.has_submitted_feedback)


class NewRoundActionTests(TestCase):
    """כפתור «סבב חדש» — מעתיק את ההגדרות ולא את החניכים."""

    def setUp(self):
        self.staff = User.objects.create_superuser(
            username="ops", password="a-long-test-password", can_manage_users=True,
        )
        self.client.force_login(self.staff)

        customer = Client.objects.create(name="ארגון לדוגמה")
        self.project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        self.course = Course.objects.create(name="רענון קיץ")
        self.source = Training.objects.create(
            project=self.project, course=self.course,
            start_date=date(2026, 9, 7), expected_trainees=4,
            certificate_course_name="רענון קיץ - נהיגה מתקדמת",
        )
        trainee = Trainee.objects.create(full_name="חניך קודם")
        Enrollment.objects.create(training=self.source, trainee=trainee, serial=1)

    def test_it_copies_the_settings(self):
        self.client.get(f"/admin/training/training/{self.source.pk}/new-round/")

        fresh = Training.objects.exclude(pk=self.source.pk).get()
        self.assertEqual(fresh.course, self.course)
        self.assertEqual(fresh.project, self.project)
        self.assertEqual(fresh.expected_trainees, 4)
        self.assertEqual(fresh.certificate_course_name, "רענון קיץ - נהיגה מתקדמת")

    def test_it_does_not_copy_trainees(self):
        self.client.get(f"/admin/training/training/{self.source.pk}/new-round/")

        fresh = Training.objects.exclude(pk=self.source.pk).get()
        self.assertEqual(fresh.enrollments.count(), 0)

    def test_it_leaves_the_date_empty_so_it_must_be_set(self):
        """שני מופעים באותו תאריך אינם מובחנים זה מזה."""
        self.client.get(f"/admin/training/training/{self.source.pk}/new-round/")

        fresh = Training.objects.exclude(pk=self.source.pk).get()
        self.assertIsNone(fresh.start_date)

    def test_the_original_round_is_untouched(self):
        self.client.get(f"/admin/training/training/{self.source.pk}/new-round/")

        self.source.refresh_from_db()
        self.assertEqual(self.source.enrollments.count(), 1)
        self.assertEqual(self.source.start_date, date(2026, 9, 7))


class ReusedOccurrenceGuardTests(TestCase):
    """
    יצירת משוב נוסף על מופע שכבר הוגשו עליו משובים היא כמעט תמיד
    טעות, ולכן היא נעצרת עם הסבר.
    """

    def setUp(self):
        self.staff = User.objects.create_superuser(
            username="ops", password="a-long-test-password", can_manage_users=True,
        )
        self.client.force_login(self.staff)

        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        course = Course.objects.create(name="רענון קיץ")
        self.training = Training.objects.create(
            project=project, course=course, start_date=date(2026, 9, 7)
        )
        criterion = Criterion.objects.create(title="נהיגת שטח")
        form = FeedbackForm.objects.create(training=self.training)
        form.add_criterion(criterion, order=1)
        assignment = FeedbackAssignment.objects.create(
            form=form, instructor=Instructor.objects.create(full_name="מדריך")
        )
        trainee = Trainee.objects.create(full_name="חניך")
        enrollment = Enrollment.objects.create(
            training=self.training, trainee=trainee, serial=1
        )
        self.response = FeedbackResponse.objects.create(
            assignment=assignment, enrollment=enrollment,
            status=ResponseStatus.SUBMITTED,
        )

    def test_the_occurrence_is_marked_as_already_submitted(self):
        self.assertTrue(self.training.has_submitted_feedback)

    def test_a_second_feedback_on_a_finished_round_is_refused(self):
        """זה המסלול שבו נתקלים בפועל: בחירת המופע הישן במסך תבנית משוב."""
        from django.core.exceptions import ValidationError

        second = FeedbackForm(training=self.training)

        with self.assertRaises(ValidationError) as caught:
            second.full_clean()

        self.assertIn("training", caught.exception.message_dict)
        self.assertIn(
            "מופע חדש", " ".join(caught.exception.message_dict["training"])
        )

    def test_a_fresh_occurrence_accepts_a_feedback(self):
        fresh = Training.objects.create(
            project=self.training.project,
            course=self.training.course,
            start_date=date(2026, 9, 8),
        )

        FeedbackForm(training=fresh).full_clean()   # לא אמור להרים שגיאה

    def test_editing_an_existing_feedback_is_still_allowed(self):
        """ההגנה חלה על יצירה בלבד, ולא חוסמת עריכה של משוב קיים."""
        existing = FeedbackForm.objects.get(training=self.training)

        existing.full_clean()


class DuplicateTemplateTests(TestCase):
    """
    שכפול תבנית משוב לאימון אחר: אותם קריטריונים ואותו נוסח,
    בלי אף משוב שמולא.
    """

    def setUp(self):
        self.staff = User.objects.create_superuser(
            username="ops", password="a-long-test-password", can_manage_users=True,
        )
        self.client.force_login(self.staff)

        customer = Client.objects.create(name="ארגון לדוגמה")
        self.project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        self.course = Course.objects.create(name="רענון קיץ")
        self.instructor = Instructor.objects.create(full_name="עידן ווסקו")

        self.monday = Training.objects.create(
            project=self.project, course=self.course,
            start_date=date(2026, 9, 7), expected_trainees=4,
        )
        self.template = FeedbackForm.objects.create(
            training=self.monday, include_exam_score=True,
            notes_to_instructor="להקפיד על דגשי בטיחות",
        )
        for order, title in enumerate(["נהיגת שטח", "בדיקות מקדימות"], start=1):
            criterion = Criterion.objects.create(title=title, description="נוסח מהמאגר")
            self.template.add_criterion(criterion, order=order)

        # נוסח שהותאם ידנית — זה מה שלא רוצים להקליד שוב
        edited = self.template.items.first()
        edited.description_snapshot = "נוסח שהותאם להדרכה הזו"
        edited.save()

        # ומשוב שכבר מולא על הסבב הראשון
        assignment = FeedbackAssignment.objects.create(
            form=self.template, instructor=self.instructor
        )
        trainee = Trainee.objects.create(full_name="חניך של יום ראשון")
        enrollment = Enrollment.objects.create(
            training=self.monday, trainee=trainee, serial=1
        )
        FeedbackResponse.objects.create(
            assignment=assignment, enrollment=enrollment,
            status=ResponseStatus.APPROVED,
        )

        self.tuesday = Training.objects.create(
            project=self.project, course=self.course, start_date=date(2026, 9, 14)
        )

    def test_the_criteria_come_across(self):
        copy = self.template.duplicate_to(self.tuesday)

        self.assertEqual(copy.items.count(), 2)
        self.assertEqual(
            list(copy.items.values_list("title_snapshot", flat=True)),
            ["נהיגת שטח", "בדיקות מקדימות"],
        )

    def test_the_edited_wording_comes_across(self):
        """זו הסיבה העיקרית לשכפל במקום לבנות מחדש."""
        copy = self.template.duplicate_to(self.tuesday)

        self.assertEqual(
            copy.items.first().description_snapshot, "נוסח שהותאם להדרכה הזו"
        )

    def test_the_settings_come_across(self):
        copy = self.template.duplicate_to(self.tuesday)

        self.assertTrue(copy.include_exam_score)
        self.assertEqual(copy.notes_to_instructor, "להקפיד על דגשי בטיחות")

    def test_no_feedback_comes_across(self):
        """המשובים תלויים בקישור למדריך, ולא בשורות התבנית."""
        copy = self.template.duplicate_to(self.tuesday)

        self.assertEqual(copy.assignments.count(), 0)
        self.assertFalse(self.tuesday.has_submitted_feedback)
        self.assertEqual(self.tuesday.enrollments.count(), 0)

    def test_the_source_is_untouched(self):
        self.template.duplicate_to(self.tuesday)

        self.assertEqual(self.template.items.count(), 2)
        self.assertEqual(self.template.assignments.count(), 1)
        self.assertTrue(self.monday.has_submitted_feedback)

    def test_an_occurrence_that_already_ran_is_refused(self):
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            self.template.duplicate_to(self.monday)

    def test_the_screen_copies_and_opens_the_new_template(self):
        page = self.client.post(
            f"/admin/feedback/feedbackform/{self.template.pk}/duplicate/",
            {"mode": "existing", "training": self.tuesday.pk},
        )

        copy = FeedbackForm.objects.get(training=self.tuesday)
        self.assertRedirects(
            page, f"/admin/feedback/feedbackform/{copy.pk}/change/"
        )
        self.assertEqual(copy.items.count(), 2)

    def test_a_new_round_carries_the_template_along(self):
        """«פתיחת סבב חדש» מביא איתו את התבנית, בלי המילויים."""
        self.client.get(f"/admin/training/training/{self.monday.pk}/new-round/")

        fresh = Training.objects.exclude(
            pk__in=[self.monday.pk, self.tuesday.pk]
        ).get()
        copy = fresh.feedback_forms.get()

        self.assertEqual(copy.items.count(), 2)
        self.assertEqual(copy.assignments.count(), 0)
