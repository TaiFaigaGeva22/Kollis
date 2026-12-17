"""
בדיקות למבחן המסכם.

הרצה:  python manage.py test apps.exams
"""

from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.training.models import Client, Enrollment, Project, Trainee, Training

from .models import Exam, ExamAttempt, ExamLink, Question, QuestionOption

User = get_user_model()


class ExamFixture(TestCase):
    """מבחן בן שלוש שאלות, וקישור אחד שעובר בקבוצה."""

    def setUp(self):
        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        self.training = Training.objects.create(
            project=project, name="רענון קיץ",
            start_date=date(2026, 9, 7), expected_trainees=4,
        )
        self.exam = Exam.objects.create(training=self.training, pass_mark=70)

        for number in range(1, 4):
            question = Question.objects.create(text=f"שאלה מספר {number}?")
            for letter in range(4):
                QuestionOption.objects.create(
                    question=question,
                    text=f"תשובה {letter} לשאלה {number}",
                    is_correct=(letter == 0),
                    order=letter,
                )
            self.exam.add_question(question, order=number)

        self.link = ExamLink.objects.create(exam=self.exam)

    def _start(self, name):
        return self.client.post(f"/e/{self.link.token}/", {"full_name": name})

    def _answers_for(self, attempt, right_count):
        """בונה מילון תשובות: כמה נכונות, והשאר שגויות."""
        data = {}
        for index, answer in enumerate(attempt.answers.select_related("item")):
            options = list(answer.item.options.all())
            data[f"q{answer.item_id}"] = (
                options[0].id if index < right_count else options[1].id
            )
        return data


class OneLinkManyTraineesTests(ExamFixture):
    """
    קישור אחד עובר בקבוצה, וכל חניך מזדהה בשמו ונבחן בנפרד.

    זה ההבדל המרכזי מהמשוב, שבו הקישור אישי למדריך אחד.
    """

    def test_four_trainees_open_the_same_link(self):
        for name in ["חניך א", "חניך ב", "חניך ג", "חניך ד"]:
            self._start(name)

        self.assertEqual(self.link.attempts.count(), 4)

    def test_each_one_gets_his_own_private_address(self):
        self._start("חניך א")
        self._start("חניך ב")

        tokens = set(self.link.attempts.values_list("token", flat=True))

        self.assertEqual(len(tokens), 2)

    def test_the_name_is_matched_to_an_existing_trainee(self):
        """כדי שהציון יגיע לבדו למשוב ולסיכום."""
        trainee = Trainee.objects.create(full_name="חניך רשום")
        Enrollment.objects.create(
            training=self.training, trainee=trainee, serial=1
        )

        self._start("חניך רשום")

        self.assertEqual(ExamAttempt.objects.get().trainee, trainee)

    def test_an_unknown_name_is_still_accepted(self):
        """רשימת החניכים לא תמיד מוזנת מראש."""
        self._start("מישהו שלא במערכת")

        attempt = ExamAttempt.objects.get()
        self.assertIsNone(attempt.trainee)
        self.assertEqual(attempt.full_name, "מישהו שלא במערכת")

    def test_a_name_is_required(self):
        self.client.post(f"/e/{self.link.token}/", {"full_name": " "})

        self.assertEqual(ExamAttempt.objects.count(), 0)


class GradingTests(ExamFixture):
    """חישוב הציון והצגת התוצאה."""

    def _submit(self, name, right_count):
        self._start(name)
        attempt = ExamAttempt.objects.get(full_name=name)
        data = self._answers_for(attempt, right_count)
        data["action"] = "submit"
        self.client.post(
            f"/e/{self.link.token}/t/{attempt.token}/fill/", data
        )
        attempt.refresh_from_db()
        return attempt

    def test_all_correct_is_a_hundred(self):
        attempt = self._submit("חניך מצטיין", 3)

        self.assertEqual(attempt.score, 100)
        self.assertTrue(attempt.passed)

    def test_one_of_three_is_a_third(self):
        attempt = self._submit("חניך", 1)

        self.assertEqual(attempt.score, 33)
        self.assertFalse(attempt.passed)

    def test_an_unanswered_exam_cannot_be_submitted(self):
        self._start("חניך")
        attempt = ExamAttempt.objects.get()

        self.client.post(
            f"/e/{self.link.token}/t/{attempt.token}/fill/", {"action": "submit"}
        )

        attempt.refresh_from_db()
        self.assertFalse(attempt.is_submitted)

    def test_saving_in_the_middle_keeps_the_answers(self):
        self._start("חניך")
        attempt = ExamAttempt.objects.get()
        data = self._answers_for(attempt, 2)
        data["action"] = "save"

        self.client.post(f"/e/{self.link.token}/t/{attempt.token}/fill/", data)

        attempt.refresh_from_db()
        self.assertFalse(attempt.is_submitted)
        self.assertEqual(attempt.answers.filter(chosen__isnull=False).count(), 3)

    def test_the_score_reaches_the_trainee_record(self):
        """משם הוא מגיע לבדו למשוב ולסיכום."""
        trainee = Trainee.objects.create(full_name="חניך רשום")
        enrollment = Enrollment.objects.create(
            training=self.training, trainee=trainee, serial=1
        )

        self._submit("חניך רשום", 3)

        enrollment.refresh_from_db()
        self.assertEqual(enrollment.exam_score, 100)


class AfterSubmitTests(ExamFixture):
    """מה שהחניך רואה אחרי ההגשה, ומה שנסגר בפניו."""

    def setUp(self):
        super().setUp()
        self._start("חניך")
        self.attempt = ExamAttempt.objects.get()
        data = self._answers_for(self.attempt, 2)
        data["action"] = "submit"
        self.client.post(
            f"/e/{self.link.token}/t/{self.attempt.token}/fill/", data
        )
        self.attempt.refresh_from_db()

    def test_he_sees_his_answers_with_right_and_wrong(self):
        body = self.client.get(
            f"/e/{self.link.token}/t/{self.attempt.token}/"
        ).content.decode()

        self.assertIn("סימנת", body)
        self.assertIn("התשובה הנכונה", body)
        self.assertIn(str(self.attempt.score), body)

    def test_the_private_address_keeps_working(self):
        """כדי שאפשר יהיה לעבור על המבחן בכיתה עם המדריך."""
        page = self.client.get(f"/e/{self.link.token}/t/{self.attempt.token}/")

        self.assertEqual(page.status_code, 200)

    def test_the_group_link_is_closed_to_him(self):
        page = self.client.post(f"/e/{self.link.token}/", {"full_name": "חניך"})

        self.assertContains(page, "המבחן כבר הוגש")
        self.assertEqual(self.link.attempts.count(), 1)

    def test_the_group_link_still_works_for_someone_else(self):
        self._start("חניך אחר")

        self.assertEqual(self.link.attempts.count(), 2)


class RefresherTests(ExamFixture):
    """
    אותו חניך שחוזר לרענון בתאריך אחר נבחן שוב.

    החסימה היא על הצמד «שם ומופע אימון», ולא על השם לבדו.
    """

    def test_the_same_name_can_be_examined_in_another_round(self):
        self._start("חניך חוזר")
        first = ExamAttempt.objects.get()
        data = self._answers_for(first, 3)
        data["action"] = "submit"
        self.client.post(f"/e/{self.link.token}/t/{first.token}/fill/", data)

        later = Training.objects.create(
            project=self.training.project, name="רענון קיץ",
            start_date=date(2027, 3, 1),
        )
        second_exam = self.exam.duplicate_to(later)
        second_link = ExamLink.objects.create(exam=second_exam)

        self.client.post(f"/e/{second_link.token}/", {"full_name": "חניך חוזר"})

        self.assertEqual(second_link.attempts.count(), 1)
        self.assertEqual(ExamAttempt.objects.count(), 2)

    def test_the_copy_carries_the_questions_and_not_the_answers(self):
        self._start("חניך")
        later = Training.objects.create(
            project=self.training.project, name="רענון קיץ",
            start_date=date(2027, 3, 1),
        )

        copy = self.exam.duplicate_to(later)

        self.assertEqual(copy.items.count(), 3)
        self.assertEqual(copy.items.first().options.count(), 4)
        self.assertFalse(hasattr(copy, "link"))


class QuestionBankTests(TestCase):
    """מאגר השאלות אינו משויך ללקוח, והנוסח מוקפא בהרכבת המבחן."""

    def setUp(self):
        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        self.training = Training.objects.create(project=project, name="רענון קיץ")
        self.exam = Exam.objects.create(training=self.training)

        self.question = Question.objects.create(text="מערכת ABS היא?")
        for index in range(4):
            QuestionOption.objects.create(
                question=self.question, text=f"אפשרות {index}",
                is_correct=(index == 2), order=index,
            )

    def test_a_question_belongs_to_no_client(self):
        self.assertFalse(hasattr(self.question, "client"))

    def test_the_wording_is_copied_into_the_exam(self):
        item = self.exam.add_question(self.question)

        self.assertEqual(item.text_snapshot, "מערכת ABS היא?")
        self.assertEqual(item.options.count(), 4)
        self.assertEqual(item.correct_option.text_snapshot, "אפשרות 2")

    def test_editing_the_bank_later_does_not_change_a_built_exam(self):
        item = self.exam.add_question(self.question)

        self.question.text = "נוסח חדש לגמרי"
        self.question.save()

        item.refresh_from_db()
        self.assertEqual(item.text_snapshot, "מערכת ABS היא?")

    def test_editing_the_exam_does_not_change_the_bank(self):
        item = self.exam.add_question(self.question)

        item.text_snapshot = "נוסח שהותאם למבחן הזה"
        item.save()

        self.question.refresh_from_db()
        self.assertEqual(self.question.text, "מערכת ABS היא?")

    def test_a_question_without_one_correct_answer_is_refused(self):
        from django.core.exceptions import ValidationError

        self.question.options.update(is_correct=False)

        with self.assertRaises(ValidationError):
            self.question.full_clean()
