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
)

from .models import (
    Criterion,
    FeedbackAssignment,
    FeedbackForm,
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

        client = Client.objects.create(name="רשות העתיקות")
        project = Project.objects.create(name="הדרכת נהיגה", client=client)
        self.training = Training.objects.create(
            project=project,
            name="מחזור אוגוסט",
            training_type=self.ttype,
            start_date=date(2026, 8, 25),
            end_date=date(2026, 8, 26),
            vehicle_type="טויוטה היילקס",
        )

        self.trainees = []
        for index, name in enumerate(["שמואל פלהיימר", "חיים כהן", "תומר קדמי"], start=1):
            trainee = Trainee.objects.create(full_name=name, organization="רשות העתיקות")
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
        self.assertIn("רשות העתיקות", body)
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


class SummaryAggregationTests(TestCase):
    """תשובה 5.9 — הממוצע הקבוצתי לכל קריטריון, שהוורד הקיים לא נותן."""

    def setUp(self):
        client = Client.objects.create(name="רכבת ישראל")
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

    def test_new_criteria_can_be_added_at_any_time(self):
        before = Criterion.objects.count()
        Criterion.objects.create(title="קריטריון חדש לגמרי", description="נוסף תוך כדי עבודה")
        self.assertEqual(Criterion.objects.count(), before + 1)
