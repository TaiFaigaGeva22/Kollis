"""
בדיקות מקצה לקצה למסלול המשוב.

הרצה:  python manage.py test

הבדיקות רצות על מסד נתונים זמני שנוצר ונמחק אוטומטית — הן לא נוגעות
בנתונים האמיתיים.
"""

from datetime import date

from django.test import TestCase

from apps.summaries.models import TrainingSummary
from apps.training.models import (
    Client,
    Enrollment,
    Instructor,
    Project,
    Trainee,
    Training,
    TrainingType,
    Vehicle,
)

from .models import (
    MIN_NOTES_PER_TYPE,
    Criterion,
    FeedbackAssignment,
    FeedbackForm,
    FeedbackFormCriterion,
    FeedbackNote,
    FeedbackRating,
    FeedbackResponse,
    NoteType,
    ResponseStatus,
)


class FeedbackFlowTests(TestCase):
    """המסלול המלא: בניית טופס ← מילוי בקישור ← הגשה ← אישור ← ממוצעים."""

    def setUp(self):
        self.ttype = TrainingType.objects.create(name="משולב שטח וכביש", order=1)

        self.criteria = [
            Criterion.objects.create(title=f"קריטריון {n}", description=f"מפרט {n}", order=n)
            for n in range(1, 4)
        ]

        client = Client.objects.create(name="רשות לדוגמה")
        project = Project.objects.create(
            name="הדרכת נהיגה", client=client, training_type=self.ttype,
        )
        self.training = Training.objects.create(
            project=project,
            name="מחזור אוגוסט",
            start_date=date(2026, 8, 25),
            end_date=date(2026, 8, 26),
        )
        self.training.vehicles.add(Vehicle.objects.create(name="טויוטה היילקס"))

        self.trainees = []
        for index, name in enumerate(["ישראל ישראלי", "משה לוי", "דוד מזרחי"], start=1):
            trainee = Trainee.objects.create(full_name=name, organization="רשות לדוגמה")
            Enrollment.objects.create(training=self.training, trainee=trainee, serial=index)
            self.trainees.append(trainee)

        self.instructor = Instructor.objects.create(
            full_name="מדריך לדוגמה", email="demo@example.com"
        )

        self.form = FeedbackForm.objects.create(
            training=self.training, title="משוב נהגים", include_exam_score=True
        )
        for order, criterion in enumerate(self.criteria, start=1):
            self.form.add_criterion(criterion, order=order)

        self.assignment = FeedbackAssignment.objects.create(
            form=self.form, instructor=self.instructor
        )
        self.token = self.assignment.token

    # -- עזרים ---------------------------------------------------

    def _valid_payload(self, base_score=4, exam=85):
        payload = {"action": "save", "exam_score": str(exam)}
        for item in self.form.items.all():
            payload[f"score_{item.id}"] = str(base_score)
            payload[f"comment_{item.id}"] = f"פירוט מילולי עבור {item.title_snapshot}"
        payload["note_improve"] = ["שיפור ראשון", "שיפור שני"]
        payload["note_maintain"] = ["שימור ראשון", "שימור שני"]
        return payload

    def _fill_all(self):
        for enrollment in self.training.enrollments.all():
            self.client.post(
                f"/f/{self.token}/t/{enrollment.id}/", self._valid_payload()
            )

    # -- מסכים ---------------------------------------------------

    def test_overview_shows_client_and_trainees(self):
        response = self.client.get(f"/f/{self.token}/")
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("רשות לדוגמה", body)
        for trainee in self.trainees:
            self.assertIn(trainee.full_name, body)

    def test_one_link_covers_every_trainee_in_the_training(self):
        """
        מדריך מקבל קישור אחד לכל האימון, לא קישור לכל חניך.
        """
        page = self.client.get(f"/f/{self.token}/")
        body = page.content.decode()

        for trainee in self.trainees:
            self.assertIn(trainee.full_name, body)
        # ולכל אחד יש כניסה לטופס שלו מתוך אותו עמוד
        for enrollment in self.training.enrollments.all():
            self.assertIn(f"/f/{self.token}/t/{enrollment.id}/", body)

    def test_a_second_instructor_gets_a_different_link(self):
        second = Instructor.objects.create(full_name="מדריך שני")
        other = FeedbackAssignment.objects.create(form=self.form, instructor=second)

        self.assertNotEqual(other.token, self.token)
        self.assertEqual(self.client.get(f"/f/{other.token}/").status_code, 200)

    def test_fill_page_lists_every_criterion(self):
        enrollment = self.training.enrollments.first()
        response = self.client.get(f"/f/{self.token}/t/{enrollment.id}/")
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        for criterion in self.criteria:
            self.assertIn(criterion.title, body)

    # -- ולידציה -------------------------------------------------

    def test_empty_feedback_is_reported_incomplete(self):
        enrollment = self.training.enrollments.first()
        self.client.post(f"/f/{self.token}/t/{enrollment.id}/", {"action": "save"})

        response = FeedbackResponse.objects.get(
            assignment=self.assignment, enrollment=enrollment
        )
        problems = response.missing_for_submit()

        self.assertTrue(any("חסר דירוג" in p for p in problems))
        self.assertTrue(any("דגשים לשיפור" in p for p in problems))
        self.assertTrue(any("דגשים לשימור" in p for p in problems))

    def test_one_note_is_not_enough(self):
        """תשובה 5.8 — נדרשים לפחות שני דגשים מכל סוג."""
        enrollment = self.training.enrollments.first()
        payload = self._valid_payload()
        payload["note_improve"] = ["רק דגש אחד"]
        self.client.post(f"/f/{self.token}/t/{enrollment.id}/", payload)

        response = FeedbackResponse.objects.get(
            assignment=self.assignment, enrollment=enrollment
        )
        self.assertTrue(any("דגשים לשיפור" in p for p in response.missing_for_submit()))

    def test_missing_comment_blocks_submit(self):
        """דירוג בלי פירוט מילולי אינו מספיק."""
        enrollment = self.training.enrollments.first()
        payload = self._valid_payload()
        first_item = self.form.items.first()
        payload[f"comment_{first_item.id}"] = ""
        self.client.post(f"/f/{self.token}/t/{enrollment.id}/", payload)

        response = FeedbackResponse.objects.get(
            assignment=self.assignment, enrollment=enrollment
        )
        self.assertTrue(
            any("חסר פירוט מילולי" in p for p in response.missing_for_submit())
        )

    def test_submit_blocked_while_anything_incomplete(self):
        enrollment = self.training.enrollments.first()
        self.client.post(f"/f/{self.token}/t/{enrollment.id}/", {"action": "save"})

        self.client.post(f"/f/{self.token}/submit/")

        self.assertEqual(
            FeedbackResponse.objects.filter(
                assignment=self.assignment, status=ResponseStatus.SUBMITTED
            ).count(),
            0,
        )

    # -- מסלול מלא -----------------------------------------------

    def test_full_flow_saves_ratings_and_notes(self):
        self._fill_all()

        response = FeedbackResponse.objects.get(
            assignment=self.assignment, enrollment=self.training.enrollments.first()
        )
        self.assertEqual(response.missing_for_submit(), [])
        self.assertEqual(response.ratings.count(), len(self.criteria))
        self.assertEqual(response.notes.filter(note_type=NoteType.IMPROVE).count(), 2)
        self.assertEqual(response.notes.filter(note_type=NoteType.MAINTAIN).count(), 2)
        self.assertEqual(response.exam_score, 85)

    def test_submit_all_moves_every_response_to_submitted(self):
        self._fill_all()

        result = self.client.post(f"/f/{self.token}/submit/")

        self.assertEqual(result.status_code, 302)
        self.assertEqual(
            FeedbackResponse.objects.filter(
                assignment=self.assignment, status=ResponseStatus.SUBMITTED
            ).count(),
            self.training.enrollments.count(),
        )

    def test_resaving_notes_does_not_duplicate_them(self):
        enrollment = self.training.enrollments.first()
        self.client.post(f"/f/{self.token}/t/{enrollment.id}/", self._valid_payload())
        self.client.post(f"/f/{self.token}/t/{enrollment.id}/", self._valid_payload())

        response = FeedbackResponse.objects.get(
            assignment=self.assignment, enrollment=enrollment
        )
        self.assertEqual(response.notes.filter(note_type=NoteType.IMPROVE).count(), 2)

    # -- אבטחת הקישור --------------------------------------------

    def test_unknown_token_is_404(self):
        self.assertEqual(self.client.get("/f/notarealtoken/").status_code, 404)

    def test_revoked_link_is_blocked(self):
        self.assignment.is_revoked = True
        self.assignment.save()
        self.assertEqual(self.client.get(f"/f/{self.token}/").status_code, 404)

    def test_approving_publishes_the_exam_score_to_the_enrollment(self):
        """הציון מוזן במשוב, אבל טבלת הסיכום קוראת אותו משיוך החניך."""
        enrollment = self.training.enrollments.first()
        self.client.post(
            f"/f/{self.token}/t/{enrollment.id}/", self._valid_payload(exam=88)
        )
        response = FeedbackResponse.objects.get(
            assignment=self.assignment, enrollment=enrollment
        )
        self.assertIsNone(enrollment.exam_score)

        response.approve()

        enrollment.refresh_from_db()
        self.assertEqual(enrollment.exam_score, 88)

    def test_approving_without_an_exam_score_leaves_the_enrollment_alone(self):
        enrollment = self.training.enrollments.first()
        enrollment.exam_score = 75
        enrollment.save()

        response = FeedbackResponse.objects.create(
            assignment=self.assignment,
            enrollment=self.training.enrollments.last(),
        )
        response.approve()

        enrollment.refresh_from_db()
        self.assertEqual(enrollment.exam_score, 75)

    def test_instructor_cannot_edit_after_submitting(self):
        self._fill_all()
        self.client.post(f"/f/{self.token}/submit/")

        enrollment = self.training.enrollments.first()
        self.client.post(
            f"/f/{self.token}/t/{enrollment.id}/", self._valid_payload(base_score=1)
        )

        response = FeedbackResponse.objects.get(
            assignment=self.assignment, enrollment=enrollment
        )
        self.assertNotEqual(response.ratings.first().score, 1)


class InstructorAddsTraineesTests(FeedbackFlowTests):
    """
    תשובה 4.1 — רשימת החניכים מגיעה לפעמים רק בבוקר האימון, ולכן המדריך
    יכול להזין אותה בעצמו מתוך הקישור.
    """

    def setUp(self):
        super().setUp()
        self.form.instructor_adds_trainees = True
        self.form.save()

    def test_the_instructor_enters_names_by_default(self):
        """
        זה מצב העבודה הרגיל: רשימת החניכים לא מוכנה לפני השליחה.
        משוב חדש נוצר עם הסימון דלוק, בלי שצריך לזכור לסמן.
        """
        fresh = FeedbackForm.objects.create(training=self.training)

        self.assertTrue(fresh.instructor_adds_trainees)

    def test_the_name_screen_is_closed_unless_enabled(self):
        self.form.instructor_adds_trainees = False
        self.form.save()

        page = self.client.get(f"/f/{self.token}/new/")

        self.assertEqual(page.status_code, 302)

    def test_an_empty_list_tells_the_instructor_what_to_do(self):
        """
        מסך ריק שאומר «לחיצה על שם פותחת את המשוב שלו» כשאין אף שם
        הוא מבוי סתום. ההנחיה חייבת להתאים למצב.
        """
        self.training.enrollments.all().delete()
        self.training.expected_trainees = None
        self.training.save()

        body = self.client.get(f"/f/{self.token}/").content.decode()

        self.assertNotIn("לחיצה על שם פותחת", body)
        self.assertIn("אפשר להוסיף", body)

    def test_the_name_screen_opens_when_enabled(self):
        page = self.client.get(f"/f/{self.token}/new/")

        self.assertEqual(page.status_code, 200)
        self.assertIn("שם מלא של החניך", page.content.decode())

    def test_instructor_enters_a_name_and_lands_on_the_feedback_form(self):
        before = self.training.enrollments.count()

        result = self.client.post(f"/f/{self.token}/new/", {
            "full_name": "דני לוי", "organization": "רשות לדוגמה",
        })

        self.assertEqual(self.training.enrollments.count(), before + 1)
        enrollment = self.training.enrollments.get(trainee__full_name="דני לוי")
        self.assertTrue(enrollment.added_via_link)
        self.assertRedirects(
            result, f"/f/{self.token}/t/{enrollment.id}/"
        )

    def test_an_existing_trainee_is_reused_so_history_survives(self):
        """
        אותו אדם שחוזר לאימון נוסף חייב להתחבר לרשומה הקיימת שלו,
        אחרת ההיסטוריה שלו (דרישה 4.4) נשברת לשתי רשומות נפרדות.
        """
        existing = Trainee.objects.create(
            full_name="חוזר שוב", organization="ארגון לדוגמה"
        )

        self.client.post(f"/f/{self.token}/new/", {
            "full_name": "חוזר שוב", "organization": "ארגון לדוגמה",
        })

        self.assertEqual(Trainee.objects.filter(full_name="חוזר שוב").count(), 1)
        self.assertTrue(existing.enrollments.filter(training=self.training).exists())

    def test_matching_ignores_case_and_extra_spaces(self):
        Trainee.objects.create(full_name="דנה כהן", organization="ארגון לדוגמה")

        self.client.post(f"/f/{self.token}/new/", {
            "full_name": "  דנה   כהן  ", "organization": "ארגון לדוגמה",
        })

        self.assertEqual(Trainee.objects.filter(full_name="דנה כהן").count(), 1)

    def test_the_same_trainee_cannot_be_added_twice(self):
        self.client.post(f"/f/{self.token}/new/", {"full_name": "דני לוי"})
        before = self.training.enrollments.count()

        self.client.post(f"/f/{self.token}/new/", {"full_name": "דני לוי"})

        self.assertEqual(self.training.enrollments.count(), before)

    def test_a_blank_name_is_rejected(self):
        before = self.training.enrollments.count()

        self.client.post(f"/f/{self.token}/new/", {"full_name": "   "})

        self.assertEqual(self.training.enrollments.count(), before)

    def test_adding_is_refused_when_the_setting_is_off(self):
        self.form.instructor_adds_trainees = False
        self.form.save()
        before = self.training.enrollments.count()

        self.client.post(f"/f/{self.token}/new/", {"full_name": "לא אמור להיכנס"})

        self.assertEqual(self.training.enrollments.count(), before)

    # -- הסרה ----------------------------------------------------

    def test_instructor_can_remove_a_trainee_they_added(self):
        self.client.post(f"/f/{self.token}/new/", {"full_name": "טעות בהקלדה"})
        enrollment = self.training.enrollments.get(trainee__full_name="טעות בהקלדה")

        self.client.post(f"/f/{self.token}/t/{enrollment.id}/remove/")

        self.assertFalse(
            self.training.enrollments.filter(pk=enrollment.pk).exists()
        )

    def test_the_ops_list_cannot_be_removed_by_the_instructor(self):
        enrollment = self.training.enrollments.filter(added_via_link=False).first()

        self.client.post(f"/f/{self.token}/t/{enrollment.id}/remove/")

        self.assertTrue(self.training.enrollments.filter(pk=enrollment.pk).exists())

    def test_a_trainee_with_submitted_feedback_cannot_be_removed(self):
        self.client.post(f"/f/{self.token}/new/", {"full_name": "כבר הוגש"})
        enrollment = self.training.enrollments.get(trainee__full_name="כבר הוגש")
        self.client.post(
            f"/f/{self.token}/t/{enrollment.id}/", self._valid_payload()
        )
        response = FeedbackResponse.objects.get(
            assignment=self.assignment, enrollment=enrollment
        )
        response.submit()

        self.client.post(f"/f/{self.token}/t/{enrollment.id}/remove/")

        self.assertTrue(self.training.enrollments.filter(pk=enrollment.pk).exists())


class TraineeCountSlotsTests(TestCase):
    """
    שליחה בלי רשימת חניכים: קובעים כמה משובים המדריך אמור למלא,
    והוא רואה משבצות ריקות לפי המספר.
    """

    def setUp(self):
        client = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=client)
        self.training = Training.objects.create(
            project=project, name="מחזור ספטמבר", expected_trainees=4,
        )

        criterion = Criterion.objects.create(title="נהיגת שטח", order=1)
        self.form = FeedbackForm.objects.create(
            training=self.training,
            instructor_adds_trainees=True,
        )
        self.form.add_criterion(criterion, order=1)

        instructor = Instructor.objects.create(full_name="מדריך")
        self.assignment = FeedbackAssignment.objects.create(
            form=self.form, instructor=instructor
        )
        self.token = self.assignment.token

    def test_four_empty_slots_are_shown_when_nothing_is_filled(self):
        body = self.client.get(f"/f/{self.token}/").content.decode()

        for number in (1, 2, 3, 4):
            self.assertIn(f"חניך {number}", body)
        self.assertIn("0 / 4", body)

    def test_slots_shrink_as_trainees_are_entered(self):
        """אחרי חניך אחד נותרו שלוש משבצות, ממוספרות 2 עד 4."""
        self.client.post(f"/f/{self.token}/new/", {"full_name": "ראשון"})

        body = self.client.get(f"/f/{self.token}/").content.decode()

        self.assertIn("ראשון", body)
        self.assertIn("1 / 4", body)
        for number in (2, 3, 4):
            self.assertIn(f"חניך {number}", body)
        self.assertNotIn("חניך 5", body)   # לא נוספת משבצת מעבר למספר שנקבע

    def test_no_slots_remain_once_the_count_is_reached(self):
        for name in ("ראשון", "שני", "שלישי", "רביעי"):
            self.client.post(f"/f/{self.token}/new/", {"full_name": name})

        body = self.client.get(f"/f/{self.token}/").content.decode()

        self.assertIn("4 / 4", body)
        self.assertNotIn("להזנת שם ומילוי משוב", body)
        self.assertIn("הוספת חניך נוסף", body)   # אפשר עדיין לחרוג מהמספר

    def test_submission_is_blocked_while_slots_remain_empty(self):
        self.client.post(f"/f/{self.token}/new/", {"full_name": "ראשון"})

        body = self.client.get(f"/f/{self.token}/").content.decode()

        self.assertIn("יש להשלים את כל החניכים", body)

    def test_without_a_count_no_slots_are_shown_but_adding_is_open(self):
        """מספר החניכים נקבע באימון, ובלעדיו פשוט אין משבצות."""
        self.training.expected_trainees = None
        self.training.save()

        body = self.client.get(f"/f/{self.token}/").content.decode()

        self.assertNotIn("חניך 1", body)
        self.assertIn("הוספת חניך נוסף", body)


class OneClickFeedbackTests(TestCase):
    """
    כפתור «יצירת משוב» במסך האימון: במקום למלא טופס, לחיצה אחת שמביאה
    את כל מה שכבר ידוע — כותרת, מספר חניכים, והקריטריונים המתאימים.
    """

    def setUp(self):
        from django.contrib.auth import get_user_model

        self.staff = get_user_model().objects.create_superuser(
            username="ops", password="a-long-test-password"
        )
        self.client.force_login(self.staff)

        self.driving = TrainingType.objects.create(name="נהיגת שטח")
        self.drones = TrainingType.objects.create(name="הטסת רחפנים")

        self.shared = Criterion.objects.create(title="בטיחות כללית", order=1)
        self.driving_criterion = Criterion.objects.create(title="קריאת שטח", order=2)
        self.driving_criterion.training_types.add(self.driving)
        self.drone_criterion = Criterion.objects.create(title="ניווט רחפן", order=3)
        self.drone_criterion.training_types.add(self.drones)

        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(
            name="הכשרת נהגים", client=customer, training_type=self.driving,
        )
        self.training = Training.objects.create(
            project=project, name="רענון קיץ", expected_trainees=4,
        )
        self.url = f"/admin/training/training/{self.training.pk}/create-feedback/"

    def test_one_click_creates_a_feedback_with_matching_criteria(self):
        self.client.get(self.url)

        form = FeedbackForm.objects.get(training=self.training)
        titles = list(form.items.values_list("title_snapshot", flat=True))
        self.assertIn("קריאת שטח", titles)
        self.assertIn("בטיחות כללית", titles)   # ללא שיוך — מתאים לכולם
        self.assertNotIn("ניווט רחפן", titles)  # שייך לסוג הדרכה אחר

    def test_the_wording_is_copied_from_the_bank(self):
        self.driving_criterion.description = "בחירת נתיב ומעבר מכשולים"
        self.driving_criterion.save()

        self.client.get(self.url)

        item = FeedbackForm.objects.get(training=self.training).items.get(
            title_snapshot="קריאת שטח"
        )
        self.assertEqual(item.description_snapshot, "בחירת נתיב ומעבר מכשולים")

    def test_a_second_click_opens_the_existing_feedback(self):
        self.client.get(self.url)
        self.client.get(self.url)

        self.assertEqual(FeedbackForm.objects.filter(training=self.training).count(), 1)

    def test_nothing_needs_typing_after_the_click(self):
        self.client.get(self.url)
        form = FeedbackForm.objects.get(training=self.training)

        self.assertEqual(form.display_title, "רענון קיץ")
        self.assertEqual(form.subtitle, "ארגון לדוגמה · משוב נהג")
        self.assertEqual(form.slots_expected, 4)


class InheritedDetailsTests(TestCase):
    """פרטים נשלפים מהאימון ולא מוזנים שוב בתבנית המשוב."""

    def setUp(self):
        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="הכשרת נהגים", client=customer)
        self.training = Training.objects.create(
            project=project, name="רענון קיץ", expected_trainees=6,
        )
        self.form = FeedbackForm.objects.create(training=self.training)

    def test_the_title_is_built_from_the_training(self):
        self.assertEqual(self.form.display_title, "רענון קיץ")

    def test_the_client_appears_once_and_only_on_the_second_line(self):
        self.assertNotIn("ארגון לדוגמה", self.form.display_title)
        self.assertIn("ארגון לדוגמה", self.form.subtitle)

    def test_a_custom_title_still_wins(self):
        self.form.title = "נוסח מיוחד"
        self.form.save()

        self.assertEqual(self.form.display_title, "נוסח מיוחד")

    def test_the_trainee_count_comes_from_the_training(self):
        self.assertEqual(self.form.slots_expected, 6)

        self.training.expected_trainees = 9
        self.training.save()

        self.assertEqual(self.form.slots_expected, 9)

    def test_several_vehicles_are_listed_together(self):
        self.training.vehicles.add(
            Vehicle.objects.create(name="טויוטה היילקס", order=1),
            Vehicle.objects.create(name="פורד רנג׳ר", order=2),
        )

        self.assertEqual(self.form.vehicle_display, "טויוטה היילקס, פורד רנג׳ר")

    def test_no_vehicles_means_an_empty_string_not_an_error(self):
        self.assertEqual(self.form.vehicle_display, "")


class SummaryAggregationTests(TestCase):
    """תשובה 5.9 — הממוצע הקבוצתי לכל קריטריון, שהוורד הקיים לא נותן."""

    def setUp(self):
        client = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=client)
        self.training = Training.objects.create(project=project, name="מחזור 3")

        self.criterion = Criterion.objects.create(title="נהיגת שטח", order=1)
        self.form = FeedbackForm.objects.create(training=self.training, title="משוב")
        self.item = self.form.add_criterion(self.criterion, order=1)

        self.instructor = Instructor.objects.create(full_name="מדריך")
        self.assignment = FeedbackAssignment.objects.create(
            form=self.form, instructor=self.instructor
        )

        self.scores = [5, 4, 3]
        for index, score in enumerate(self.scores, start=1):
            trainee = Trainee.objects.create(full_name=f"חניך {index}")
            enrollment = Enrollment.objects.create(
                training=self.training, trainee=trainee, serial=index, exam_score=80 + index
            )
            response = FeedbackResponse.objects.create(
                assignment=self.assignment,
                enrollment=enrollment,
                status=ResponseStatus.APPROVED,
            )
            response.ratings.create(form_criterion=self.item, score=score, comment="הערה")
            response.notes.create(note_type=NoteType.IMPROVE, text=f"שיפור {index}")

        self.summary = TrainingSummary.objects.create(
            training=self.training, title="סיכום אימון"
        )

    def test_group_average_per_criterion(self):
        averages = self.summary.criteria_averages()

        self.assertEqual(len(averages), 1)
        self.assertEqual(averages[0]["title"], "נהיגת שטח")
        self.assertEqual(averages[0]["average"], 4.0)   # (5+4+3)/3
        self.assertEqual(averages[0]["count"], 3)

    def test_draft_feedback_is_excluded_from_averages(self):
        FeedbackResponse.objects.update(status=ResponseStatus.DRAFT)
        self.assertEqual(self.summary.criteria_averages(), [])

    def test_exam_table_lists_every_trainee(self):
        rows = self.summary.exam_rows

        self.assertEqual(len(rows), 3)
        self.assertEqual([r["serial"] for r in rows], [1, 2, 3])
        self.assertEqual([r["score"] for r in rows], [81, 82, 83])

    def test_instructor_notes_are_collected_for_the_summary_writer(self):
        notes = self.summary.improve_notes_from_feedback()

        self.assertEqual(len(notes), 3)
        self.assertEqual(notes[0]["instructor"], "מדריך")


class CriterionBankTests(TestCase):
    """הדרישה המפורשת: אפשר להוסיף קריטריונים בכל רגע, בלי לשבור היסטוריה."""

    def test_editing_the_bank_does_not_rewrite_existing_feedback(self):
        criterion = Criterion.objects.create(title="נוסח מקורי", description="מפרט מקורי")
        client = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=client)
        training = Training.objects.create(project=project, name="אימון")
        form = FeedbackForm.objects.create(training=training, title="משוב")
        item = form.add_criterion(criterion, order=1)

        criterion.title = "נוסח מעודכן"
        criterion.description = "מפרט מעודכן"
        criterion.save()

        item.refresh_from_db()
        self.assertEqual(item.title_snapshot, "נוסח מקורי")
        self.assertEqual(item.description_snapshot, "מפרט מקורי")

    def test_archived_criterion_survives_in_old_forms(self):
        criterion = Criterion.objects.create(title="קריטריון ישן")
        client = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=client)
        training = Training.objects.create(project=project, name="אימון")
        form = FeedbackForm.objects.create(training=training, title="משוב")
        form.add_criterion(criterion, order=1)

        criterion.is_active = False
        criterion.save()

        self.assertEqual(form.items.count(), 1)
        self.assertEqual(form.items.first().title_snapshot, "קריטריון ישן")
        self.assertFalse(Criterion.objects.filter(is_active=True).exists())

    def test_choosing_a_criterion_fills_the_wording_by_itself(self):
        """
        במסך התבנית בוחרים קריטריון מהמאגר ושומרים. הכותרת והפירוט
        חייבים להתמלא לבד — אחרת המדריך מקבל שורה ריקה.
        """
        criterion = Criterion.objects.create(
            title="נהיגת שטח",
            description="תפעול טכני, קריאת שטח, בחירת נתיב ומעבר מכשולים",
        )
        client = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=client)
        training = Training.objects.create(project=project, name="אימון")
        form = FeedbackForm.objects.create(training=training, title="משוב")

        # כמו שמירה מהמסך: רק הקריטריון נבחר, בלי להקליד נוסח
        item = FeedbackFormCriterion.objects.create(form=form, criterion=criterion)

        self.assertEqual(item.title_snapshot, "נהיגת שטח")
        self.assertEqual(
            item.description_snapshot,
            "תפעול טכני, קריאת שטח, בחירת נתיב ומעבר מכשולים",
        )

    def test_a_manual_wording_is_kept(self):
        """אם ניסחו במפורש אחרת למשוב מסוים — הנוסח שנכתב לא נדרס."""
        criterion = Criterion.objects.create(title="נוסח מהמאגר", description="פירוט מהמאגר")
        client = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=client)
        training = Training.objects.create(project=project, name="אימון")
        form = FeedbackForm.objects.create(training=training, title="משוב")

        item = FeedbackFormCriterion.objects.create(
            form=form, criterion=criterion,
            title_snapshot="נוסח מיוחד למשוב הזה",
        )

        self.assertEqual(item.title_snapshot, "נוסח מיוחד למשוב הזה")
        self.assertEqual(item.description_snapshot, "פירוט מהמאגר")

    def test_the_instructor_sees_the_title_and_the_detail_below_it(self):
        criterion = Criterion.objects.create(
            title="בדיקות מקדימות לנהיגה",
            description="נוזלים תא מנוע, גלגלים, אורות",
        )
        client = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=client)
        training = Training.objects.create(project=project, name="אימון")
        trainee = Trainee.objects.create(full_name="חניך")
        enrollment = Enrollment.objects.create(training=training, trainee=trainee)
        form = FeedbackForm.objects.create(training=training, title="משוב")
        FeedbackFormCriterion.objects.create(form=form, criterion=criterion)
        instructor = Instructor.objects.create(full_name="מדריך")
        assignment = FeedbackAssignment.objects.create(form=form, instructor=instructor)

        body = self.client.get(
            f"/f/{assignment.token}/t/{enrollment.id}/"
        ).content.decode()

        self.assertIn('class="crit-title">בדיקות מקדימות לנהיגה', body)
        self.assertIn('class="crit-desc">נוזלים תא מנוע, גלגלים, אורות', body)

    def test_adding_a_criterion_needs_nothing_but_the_choice(self):
        """
        במסך התבנית בוחרים קריטריון וזהו. אין כותרת להקליד, אין פירוט
        ואין סדר — הכל נשמר לבד.
        """
        criterion = Criterion.objects.create(
            title="נהיגה בכביש מהיר", description="צפי ותכנון, מיקום נכון בכביש",
        )
        customer = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=customer)
        training = Training.objects.create(project=project, name="אימון")
        form = FeedbackForm.objects.create(training=training)

        item = FeedbackFormCriterion.objects.create(form=form, criterion=criterion)

        self.assertEqual(item.title_snapshot, "נהיגה בכביש מהיר")
        self.assertEqual(item.description_snapshot, "צפי ותכנון, מיקום נכון בכביש")
        self.assertEqual(item.order, 1)
        self.assertEqual(
            item.preview, "נהיגה בכביש מהיר - צפי ותכנון, מיקום נכון בכביש"
        )

    def test_criteria_keep_the_order_they_were_added_in(self):
        customer = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=customer)
        training = Training.objects.create(project=project, name="אימון")
        form = FeedbackForm.objects.create(training=training)

        for name in ("ראשון", "שני", "שלישי"):
            FeedbackFormCriterion.objects.create(
                form=form, criterion=Criterion.objects.create(title=name)
            )

        self.assertEqual(
            list(form.items.values_list("title_snapshot", flat=True)),
            ["ראשון", "שני", "שלישי"],
        )
        self.assertEqual(list(form.items.values_list("order", flat=True)), [1, 2, 3])

    def test_an_explicit_order_is_respected(self):
        customer = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=customer)
        training = Training.objects.create(project=project, name="אימון")
        form = FeedbackForm.objects.create(training=training)

        item = FeedbackFormCriterion.objects.create(
            form=form, criterion=Criterion.objects.create(title="ידני"), order=7,
        )

        self.assertEqual(item.order, 7)

    def test_old_rows_are_completed_by_the_backfill(self):
        """
        תבניות שנבנו לפני שהמילוי האוטומטי נוסף נשארו עם שדות ריקים.
        הפקודה משלימה אותן, ורצה בכל העלאה.
        """
        from io import StringIO

        from django.core.management import call_command

        criterion = Criterion.objects.create(
            title="נהיגה בכביש מהיר",
            description="צפי ותכנון, מיקום נכון בכביש, הימנעות מסכנות",
        )
        client = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=client)
        training = Training.objects.create(project=project, name="אימון")
        form = FeedbackForm.objects.create(training=training, title="משוב")
        item = FeedbackFormCriterion.objects.create(form=form, criterion=criterion)

        # לדמות את המצב הישן: נוסח ריק במסד, בלי לעבור דרך השמירה
        FeedbackFormCriterion.objects.filter(pk=item.pk).update(
            title_snapshot="", description_snapshot=""
        )

        call_command("backfill_criteria", stdout=StringIO())

        item.refresh_from_db()
        self.assertEqual(item.title_snapshot, "נהיגה בכביש מהיר")
        self.assertEqual(
            item.description_snapshot, "צפי ותכנון, מיקום נכון בכביש, הימנעות מסכנות"
        )

    def test_the_backfill_never_overwrites_existing_wording(self):
        from io import StringIO

        from django.core.management import call_command

        criterion = Criterion.objects.create(title="מהמאגר", description="פירוט מהמאגר")
        client = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=client)
        training = Training.objects.create(project=project, name="אימון")
        form = FeedbackForm.objects.create(training=training, title="משוב")
        item = FeedbackFormCriterion.objects.create(
            form=form, criterion=criterion, title_snapshot="נוסח ידני",
        )
        FeedbackFormCriterion.objects.filter(pk=item.pk).update(description_snapshot="")

        call_command("backfill_criteria", stdout=StringIO())

        item.refresh_from_db()
        self.assertEqual(item.title_snapshot, "נוסח ידני")
        self.assertEqual(item.description_snapshot, "פירוט מהמאגר")

    def test_the_backfill_reports_rows_it_cannot_complete(self):
        """שורה בלי קישור למאגר — אין מהיכן להשלים, וצריך להגיד את זה."""
        from io import StringIO

        from django.core.management import call_command

        client = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=client)
        training = Training.objects.create(project=project, name="אימון")
        form = FeedbackForm.objects.create(training=training, title="משוב")
        FeedbackFormCriterion.objects.create(form=form, criterion=None)

        out = StringIO()
        call_command("backfill_criteria", stdout=out)

        self.assertIn("אינן מקושרות לקריטריון", out.getvalue())

    def test_new_criteria_can_be_added_at_any_time(self):
        before = Criterion.objects.count()
        Criterion.objects.create(title="קריטריון חדש לגמרי", description="נוסף תוך כדי עבודה")
        self.assertEqual(Criterion.objects.count(), before + 1)


class CriterionTextInTheFormScreenTests(TestCase):
    """
    בבניית משוב, בחירת קריטריון ממלאת מיד את הכותרת ואת הפירוט,
    והם פתוחים לעריכה — אותו קריטריון מנוסח קצת אחרת בין הדרכות.
    """

    def setUp(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        self.staff = User.objects.create_superuser(
            username="ops", password="a-long-test-password", can_manage_users=True,
        )
        self.client.force_login(self.staff)

        self.criterion = Criterion.objects.create(
            title="נהיגה בכביש מפותל",
            description="סדר פעולות נכון בסיבוב, קו נכון בסיבוב, עבודת הגה, בטיחות",
        )
        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        training = Training.objects.create(project=project, name="רענון קיץ")
        self.form = FeedbackForm.objects.create(training=training)

    def _change_page(self):
        return self.client.get(
            f"/admin/feedback/feedbackform/{self.form.pk}/change/"
        ).content.decode()

    def test_the_wording_is_handed_to_the_screen(self):
        """
        הנוסח נמסר עם הדף כנתונים, כדי שהמילוי יקרה ברגע הבחירה
        ובלי פנייה נוספת לשרת.
        """
        import json
        import re

        body = self._change_page()

        self.assertIn("kollis-criteria.js", body)
        raw = re.search(
            r'id="kollis-criteria"[^>]*>(.*?)</script>', body, re.DOTALL
        )
        self.assertIsNotNone(raw, "נתוני הקריטריונים אינם בדף")

        texts = json.loads(raw.group(1))
        mine = texts[str(self.criterion.pk)]

        self.assertEqual(mine["title"], "נהיגה בכביש מפותל")
        self.assertIn("סדר פעולות נכון בסיבוב", mine["description"])

    def test_the_wording_fields_are_editable(self):
        """בלי השדות האלה אי אפשר להתאים נוסח להדרכה מסוימת."""
        body = self._change_page()

        self.assertIn("title_snapshot", body)
        self.assertIn("description_snapshot", body)

    def test_an_edited_wording_is_kept_as_written(self):
        item = FeedbackFormCriterion.objects.create(
            form=self.form,
            criterion=self.criterion,
            description_snapshot="נוסח שהותאם להדרכה הזו",
        )

        item.refresh_from_db()

        self.assertEqual(item.title_snapshot, "נהיגה בכביש מפותל")
        self.assertEqual(item.description_snapshot, "נוסח שהותאם להדרכה הזו")

    def test_editing_here_does_not_touch_the_catalogue(self):
        """המאגר הוא מקור האמת למשובים הבאים, ועריכה נקודתית לא נוגעת בו."""
        FeedbackFormCriterion.objects.create(
            form=self.form, criterion=self.criterion,
            title_snapshot="כותרת אחרת למשוב הזה",
        )

        self.criterion.refresh_from_db()

        self.assertEqual(self.criterion.title, "נהיגה בכביש מפותל")


class TwoInstructorsOneTrainingTests(TestCase):
    """
    אימון אחד, שני מדריכים, וחלוקה של החניכים ביניהם.

    התרחיש שדווח: חמישה חניכים, מדריך אחד ממלא על שניים והשני על
    שלושה. קודם לכן כל מדריך ראה את כל חמשת החניכים, ולכן אף אחד
    מהם לא יכול היה להגיש — תמיד "חסרו" לו המשובים של חברו.
    """

    def setUp(self):
        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        self.training = Training.objects.create(
            project=project, name="רענון קיץ", expected_trainees=5
        )
        self.form = FeedbackForm.objects.create(training=self.training)
        self.criterion = Criterion.objects.create(title="נהיגת שטח")
        self.form.add_criterion(self.criterion, order=1)

        self.alon = FeedbackAssignment.objects.create(
            form=self.form,
            instructor=Instructor.objects.create(full_name="מדריך לדוגמה"),
            slots=2,
        )
        self.idan = FeedbackAssignment.objects.create(
            form=self.form,
            instructor=Instructor.objects.create(full_name="רון לוי"),
            slots=3,
        )

    def _add_trainee(self, assignment, name, serial):
        trainee = Trainee.objects.create(full_name=name)
        enrollment = Enrollment.objects.create(
            training=self.training, trainee=trainee, serial=serial
        )
        response = FeedbackResponse.objects.create(
            assignment=assignment, enrollment=enrollment
        )
        for item in self.form.items.all():
            FeedbackRating.objects.create(
                response=response, form_criterion=item, score=4, comment="ביצוע תקין"
            )
        for kind in (NoteType.IMPROVE, NoteType.MAINTAIN):
            for number in range(MIN_NOTES_PER_TYPE):
                FeedbackNote.objects.create(
                    response=response, note_type=kind,
                    text=f"דגש {number}", order=number,
                )
        return enrollment

    def test_each_instructor_sees_only_his_own_slot_count(self):
        self.assertEqual(self.alon.slots_expected, 2)
        self.assertEqual(self.idan.slots_expected, 3)

    def test_an_instructor_does_not_see_the_other_ones_trainees(self):
        self._add_trainee(self.alon, "חניך של אלון", 1)
        self._add_trainee(self.idan, "חניך של עידן", 2)

        body = self.client.get(f"/f/{self.alon.token}/").content.decode()

        self.assertIn("חניך של אלון", body)
        self.assertNotIn("חניך של עידן", body)

    def test_an_instructor_can_submit_his_own_part(self):
        """זה הבאג עצמו: עד עכשיו ההגשה נחסמה."""
        for serial in (1, 2):
            self._add_trainee(self.alon, f"חניך {serial}", serial)

        page = self.client.post(f"/f/{self.alon.token}/submit/", follow=True)

        self.assertEqual(page.status_code, 200)
        self.assertEqual(
            self.alon.responses.exclude(status=ResponseStatus.DRAFT).count(), 2
        )

    def test_one_instructor_submitting_does_not_submit_the_other(self):
        for serial in (1, 2):
            self._add_trainee(self.alon, f"חניך של אלון {serial}", serial)
        self._add_trainee(self.idan, "חניך של עידן", 3)

        self.client.post(f"/f/{self.alon.token}/submit/")

        self.assertEqual(
            self.idan.responses.exclude(status=ResponseStatus.DRAFT).count(), 0
        )

    def test_a_single_instructor_still_covers_the_whole_training(self):
        """
        מדריך יחיד בלי חלוקה — התנהגות ללא שינוי: הוא ממלא על כל
        החניכים של האימון. הנפילה למספר של האימון תלויה בכך שהוא
        באמת היחיד, ולכן נבדקת על משוב משלו.
        """
        other = Training.objects.create(
            project=self.training.project, name="רענון חורף", expected_trainees=5
        )
        form = FeedbackForm.objects.create(training=other)
        solo = FeedbackAssignment.objects.create(
            form=form,
            instructor=Instructor.objects.create(full_name="מדריך יחיד"),
        )

        self.assertFalse(solo.is_open_ended)
        self.assertEqual(solo.slots_expected, 5)


class NewRoundFromTemplateTests(TestCase):
    """שכפול מתוך מסך תבנית המשוב, עם תאריך חדש ובלי לפתוח אימון ידנית."""

    def setUp(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        self.staff = User.objects.create_superuser(
            username="ops", password="a-long-test-password", can_manage_users=True,
        )
        self.client.force_login(self.staff)

        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        self.training = Training.objects.create(
            project=project, name="רענון קיץ",
            start_date=date(2026, 9, 7), expected_trainees=4,
        )
        self.form = FeedbackForm.objects.create(training=self.training)
        self.form.add_criterion(Criterion.objects.create(title="נהיגת שטח"), order=1)

    def _duplicate(self, **extra):
        return self.client.post(
            f"/admin/feedback/feedbackform/{self.form.pk}/duplicate/",
            {"mode": "new", **extra},
        )

    def test_a_date_is_all_that_is_needed(self):
        self._duplicate(start_date="2026-09-14")

        fresh = Training.objects.exclude(pk=self.training.pk).get()
        self.assertEqual(fresh.start_date, date(2026, 9, 14))
        self.assertEqual(fresh.name, "רענון קיץ")
        self.assertEqual(fresh.expected_trainees, 4)

    def test_the_template_comes_with_it(self):
        self._duplicate(start_date="2026-09-14")

        fresh = Training.objects.exclude(pk=self.training.pk).get()
        self.assertEqual(fresh.feedback_forms.get().items.count(), 1)

    def test_only_one_template_is_created(self):
        """פעם אחת מהעתקה, ולא עוד אחת מפתיחת המופע."""
        self._duplicate(start_date="2026-09-14")

        fresh = Training.objects.exclude(pk=self.training.pk).get()
        self.assertEqual(fresh.feedback_forms.count(), 1)

    def test_a_missing_date_is_refused(self):
        page = self._duplicate()

        self.assertEqual(page.status_code, 200)      # נשאר במסך עם שגיאה
        self.assertEqual(Training.objects.count(), 1)


class SubmitNotificationTests(TestCase):
    """התראה במייל כשמדריך מגיש."""

    def setUp(self):
        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        self.training = Training.objects.create(
            project=project, name="רענון קיץ", expected_trainees=1
        )
        self.form = FeedbackForm.objects.create(training=self.training)
        criterion = Criterion.objects.create(title="נהיגת שטח")
        item = self.form.add_criterion(criterion, order=1)
        self.assignment = FeedbackAssignment.objects.create(
            form=self.form,
            instructor=Instructor.objects.create(full_name="רון לוי"),
            slots=1,
        )
        trainee = Trainee.objects.create(full_name="ישראל ישראלי")
        enrollment = Enrollment.objects.create(
            training=self.training, trainee=trainee, serial=1
        )
        response = FeedbackResponse.objects.create(
            assignment=self.assignment, enrollment=enrollment
        )
        FeedbackRating.objects.create(
            response=response, form_criterion=item, score=4, comment="ביצוע תקין"
        )
        for kind in (NoteType.IMPROVE, NoteType.MAINTAIN):
            for number in range(MIN_NOTES_PER_TYPE):
                FeedbackNote.objects.create(
                    response=response, note_type=kind,
                    text=f"דגש {number}", order=number,
                )

    def test_an_email_goes_out_on_submit(self):
        from django.core import mail
        from django.test import override_settings

        with override_settings(FEEDBACK_NOTIFY_EMAILS=["manager@example.co.il"]):
            self.client.post(f"/f/{self.assignment.token}/submit/")

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["manager@example.co.il"])

    def test_the_message_says_who_what_and_where(self):
        from django.core import mail
        from django.test import override_settings

        with override_settings(FEEDBACK_NOTIFY_EMAILS=["manager@example.co.il"]):
            self.client.post(f"/f/{self.assignment.token}/submit/")

        note = mail.outbox[0]
        self.assertIn("רון לוי", note.subject)
        self.assertIn("רענון קיץ", note.subject)
        self.assertIn("ארגון לדוגמה", note.body)
        self.assertIn("/admin/feedback/feedbackresponse/", note.body)

    def test_no_address_means_no_mail(self):
        from django.core import mail
        from django.test import override_settings

        with override_settings(FEEDBACK_NOTIFY_EMAILS=[]):
            self.client.post(f"/f/{self.assignment.token}/submit/")

        self.assertEqual(len(mail.outbox), 0)

    def test_a_mail_failure_does_not_break_the_submission(self):
        """המדריך סיים. תקלת דואר היא לא סיבה לאבד את העבודה שלו."""
        from unittest import mock

        from django.test import override_settings

        with override_settings(FEEDBACK_NOTIFY_EMAILS=["manager@example.co.il"]):
            with mock.patch("apps.feedback.notifications.send_mail",
                            side_effect=OSError("שרת הדואר לא זמין")):
                page = self.client.post(f"/f/{self.assignment.token}/submit/")

        self.assertEqual(page.status_code, 302)
        self.assertEqual(
            self.assignment.responses.exclude(status=ResponseStatus.DRAFT).count(), 1
        )


class OpenEndedFillingTests(TestCase):
    """
    שני מדריכים באימון, ולא ידוע מראש איך הם מתחלקים.

    כל אחד ממלא כמה חניכים שהוא אימן ומגיש כשסיים. חלוקה שרירותית
    הייתה חוסמת את מי שקיבל פחות חניכים מהצפוי.
    """

    def setUp(self):
        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        self.training = Training.objects.create(
            project=project, name="רענון קיץ", expected_trainees=5
        )
        self.form = FeedbackForm.objects.create(training=self.training)
        self.item = self.form.add_criterion(
            Criterion.objects.create(title="נהיגת שטח"), order=1
        )
        self.alon = FeedbackAssignment.objects.create(
            form=self.form,
            instructor=Instructor.objects.create(full_name="מדריך לדוגמה"),
        )
        self.idan = FeedbackAssignment.objects.create(
            form=self.form,
            instructor=Instructor.objects.create(full_name="רון לוי"),
        )

    def _fill(self, assignment, name, serial):
        trainee = Trainee.objects.create(full_name=name)
        enrollment = Enrollment.objects.create(
            training=self.training, trainee=trainee, serial=serial
        )
        response = FeedbackResponse.objects.create(
            assignment=assignment, enrollment=enrollment
        )
        FeedbackRating.objects.create(
            response=response, form_criterion=self.item, score=4, comment="תקין"
        )
        for kind in (NoteType.IMPROVE, NoteType.MAINTAIN):
            for number in range(MIN_NOTES_PER_TYPE):
                FeedbackNote.objects.create(
                    response=response, note_type=kind,
                    text=f"דגש {number}", order=number,
                )
        return enrollment

    def test_two_instructors_without_numbers_are_open_ended(self):
        self.assertTrue(self.alon.is_open_ended)
        self.assertEqual(self.alon.slots_expected, 0)

    def test_one_instructor_without_a_number_is_not(self):
        """מדריך יחיד ממשיך לקבל את מספר החניכים של האימון."""
        self.idan.delete()

        self.assertFalse(self.alon.is_open_ended)
        self.assertEqual(self.alon.slots_expected, 5)

    def test_a_number_that_was_set_wins(self):
        self.alon.slots = 2
        self.alon.save()

        self.assertFalse(self.alon.is_open_ended)
        self.assertEqual(self.alon.slots_expected, 2)

    def test_the_screen_offers_adding_without_fixed_slots(self):
        self._fill(self.alon, "חניך ראשון", 1)

        body = self.client.get(f"/f/{self.alon.token}/").content.decode()

        self.assertIn("הוספת חניך נוסף", body)
        self.assertNotIn("להזנת שם ומילוי משוב", body)   # אין משבצות ריקות

    def test_an_instructor_submits_two_while_the_other_does_three(self):
        for serial in (1, 2):
            self._fill(self.alon, f"חניך של אלון {serial}", serial)
        for serial in (3, 4, 5):
            self._fill(self.idan, f"חניך של עידן {serial}", serial)

        self.client.post(f"/f/{self.alon.token}/submit/")
        self.client.post(f"/f/{self.idan.token}/submit/")

        self.assertEqual(
            self.alon.responses.exclude(status=ResponseStatus.DRAFT).count(), 2
        )
        self.assertEqual(
            self.idan.responses.exclude(status=ResponseStatus.DRAFT).count(), 3
        )

    def test_the_admin_shows_how_many_trainees_were_covered(self):
        from django.contrib.auth import get_user_model

        from .admin import FeedbackFormAdmin

        for serial in (1, 2):
            self._fill(self.alon, f"חניך {serial}", serial)
        self.client.post(f"/f/{self.alon.token}/submit/")

        get_user_model()  # noqa: הטעינה מוודאת שהמודלים מוכנים
        shown = str(FeedbackFormAdmin.coverage_display(None, self.form))

        self.assertIn("2", shown)
        self.assertIn("5", shown)


class EditTraineeNameFromResponseTests(TestCase):
    """
    תיקון שם החניך ממסך המשוב, בכל שלב.

    השם נשמר ברשומת החניך ולא במשוב, ולכן עד עכשיו היה צריך לעבור
    למסך «חניכים» — בדיוק ברגע שעוברים על המשוב ורואים את השגיאה.
    """

    def setUp(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        self.staff = User.objects.create_superuser(
            username="ops", password="a-long-test-password", can_manage_users=True,
        )
        self.client.force_login(self.staff)

        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        self.training = Training.objects.create(
            project=project, name="רענון קיץ", expected_trainees=1
        )
        self.form = FeedbackForm.objects.create(training=self.training)
        self.item = self.form.add_criterion(
            Criterion.objects.create(title="נהיגת שטח"), order=1
        )
        self.assignment = FeedbackAssignment.objects.create(
            form=self.form,
            instructor=Instructor.objects.create(full_name="רון לוי"),
        )
        self.trainee = Trainee.objects.create(full_name="חניך לדוגמה")
        self.enrollment = Enrollment.objects.create(
            training=self.training, trainee=self.trainee, serial=1
        )
        self.response = FeedbackResponse.objects.create(
            assignment=self.assignment, enrollment=self.enrollment,
            status=ResponseStatus.APPROVED,
        )

    def _save(self, name):
        return self.client.post(
            f"/admin/feedback/feedbackresponse/{self.response.pk}/change/",
            {
                "assignment": self.assignment.pk,
                "enrollment": self.enrollment.pk,
                "trainee_name": name,
                "status": ResponseStatus.APPROVED,
                "exam_score": "",
                "reviewer_notes": "",
                "ratings-TOTAL_FORMS": "0", "ratings-INITIAL_FORMS": "0",
                "ratings-MIN_NUM_FORMS": "0", "ratings-MAX_NUM_FORMS": "1000",
                "notes-TOTAL_FORMS": "0", "notes-INITIAL_FORMS": "0",
                "notes-MIN_NUM_FORMS": "0", "notes-MAX_NUM_FORMS": "1000",
            },
        )

    def test_the_name_appears_on_the_screen(self):
        body = self.client.get(
            f"/admin/feedback/feedbackresponse/{self.response.pk}/change/"
        ).content.decode()

        self.assertIn("trainee_name", body)
        self.assertIn("חניך לדוגמה", body)

    def test_the_name_can_be_fixed_after_approval(self):
        """זה המקרה בפועל: הטעות מתגלה אחרי ההגשה."""
        self._save("חניך לדוגמה מתוקן")

        self.trainee.refresh_from_db()
        self.assertEqual(self.trainee.full_name, "חניך לדוגמה מתוקן")

    def test_the_fix_is_written_to_the_audit_log(self):
        from apps.core.models import AuditLog

        before = AuditLog.objects.count()

        self._save("חניך לדוגמה מתוקן")

        self.assertEqual(AuditLog.objects.count(), before + 1)
        self.assertIn("חניך לדוגמה מתוקן", AuditLog.objects.latest("at").note)

    def test_the_history_of_the_trainee_is_kept(self):
        """תיקון שם אינו יוצר חניך חדש — ההיסטוריה שלו נשמרת."""
        before = Trainee.objects.count()

        self._save("חניך לדוגמה מתוקן")

        self.assertEqual(Trainee.objects.count(), before)
        self.assertEqual(self.trainee.enrollments.count(), 1)

    def test_saving_without_a_change_leaves_the_log_alone(self):
        from apps.core.models import AuditLog

        before = AuditLog.objects.count()

        self._save("חניך לדוגמה")

        self.assertEqual(AuditLog.objects.count(), before)
