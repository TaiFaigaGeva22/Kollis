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


class NoAnswerLeakTests(ExamFixture):
    """
    התשובות הנכונות אינן מגיעות לדפדפן של הנבחן לפני ההגשה.

    זו לא הסתרה ויזואלית: הנתון עצמו אינו נשלח. מי שיפתח את מקור
    העמוד, יסתכל בכלי הפיתוח או יקרא את התעבורה - לא ימצא שם רמז
    לאיזו תשובה נכונה.
    """

    def setUp(self):
        super().setUp()
        self._start("חניך")
        self.attempt = ExamAttempt.objects.get()
        self.body = self.client.get(
            f"/e/{self.link.token}/t/{self.attempt.token}/fill/"
        ).content.decode()

    def test_the_word_correct_is_nowhere_on_the_page(self):
        for word in ("is_correct", "correct", "נכונה", "התשובה הנכונה"):
            with self.subTest(word=word):
                self.assertNotIn(word, self.body)

    def test_every_option_looks_the_same_in_the_markup(self):
        """אם הנכונה הייתה מסומנת אחרת, אפשר היה לזהות אותה מהמבנה."""
        import re

        for answer in self.attempt.answers.all():
            rows = re.findall(
                rf'<label class="opt"[^>]*>.*?name="q{answer.item_id}".*?</label>',
                self.body, re.DOTALL,
            )
            classes = {re.search(r'class="([^"]*)"', row).group(1) for row in rows}
            with self.subTest(question=answer.item_id):
                self.assertEqual(len(classes), 1)

    def test_the_results_page_is_closed_before_submitting(self):
        page = self.client.get(f"/e/{self.link.token}/t/{self.attempt.token}/")

        self.assertEqual(page.status_code, 302)      # מוחזר למבחן עצמו

    def test_after_submitting_the_answers_do_appear(self):
        # תשובה אחת נכונה בלבד, כדי שתהיה שאלה שבה הנכונה לא נבחרה
        data = self._answers_for(self.attempt, 1)
        data["action"] = "submit"
        self.client.post(
            f"/e/{self.link.token}/t/{self.attempt.token}/fill/", data
        )

        body = self.client.get(
            f"/e/{self.link.token}/t/{self.attempt.token}/"
        ).content.decode()

        self.assertIn("התשובה הנכונה", body)


class SeededBankTests(TestCase):
    """
    מאגר השאלות ההתחלתי, ומפתח התשובות שנמסר על ידי החברה.

    הבדיקה מקבעת את המפתח: שינוי שיסיט תשובה נכונה ייתפס כאן ולא
    אחרי שחניך ייבחן.
    """

    ANSWER_KEY = {
        "איזה סוגי הנעות": "ג",
        "מערכת ABS": "ב",
        "סדר הפעולות הנכון": "ד",
        "הציוד המינימלי": "ג",
        "מתי אשלב 4X4": "ד",
        "הנתיב הכי טוב": "ב",
        "מערכת ESP": "ג",
        "בצמיגי A/T": "ד",
        "מזהה מחלף": "א",
        "במצב H4": "ג",
    }

    def setUp(self):
        from io import StringIO

        from django.core.management import call_command

        call_command("seed_exam_questions", stdout=StringIO())

    def _letter_of_correct(self, question):
        letters = "אבגד"
        ids = list(question.options.values_list("id", flat=True))
        right = question.options.filter(is_correct=True).first()
        return letters[ids.index(right.id)] if right else "?"

    def test_all_ten_questions_are_loaded(self):
        self.assertEqual(Question.objects.count(), 10)

    def test_every_question_has_four_options(self):
        for question in Question.objects.all():
            with self.subTest(question=question.short_text):
                self.assertEqual(question.options.count(), 4)

    def test_the_answer_key_matches_what_the_company_gave(self):
        for fragment, expected in self.ANSWER_KEY.items():
            question = Question.objects.filter(text__contains=fragment).first()
            with self.subTest(question=fragment):
                self.assertIsNotNone(question, f"לא נמצאה שאלה שמכילה «{fragment}»")
                self.assertEqual(self._letter_of_correct(question), expected)

    def test_no_question_names_a_client(self):
        """המאגר משמש כל לקוח, ולכן אסור שיוזכר בו לקוח מסוים."""
        for question in Question.objects.all():
            with self.subTest(question=question.short_text):
                self.assertNotIn("רכבת", question.text)

    def test_running_it_twice_changes_nothing(self):
        from io import StringIO

        from django.core.management import call_command

        call_command("seed_exam_questions", stdout=StringIO())

        self.assertEqual(Question.objects.count(), 10)


class QuestionCopiedOnSaveTests(TestCase):
    """
    שאלה שנבחרה במסך הניהול חייבת להגיע מלאה.

    זה נשבר בפועל: המסך שמר שורה עם קישור למאגר בלבד, והנבחן ראה
    עשרה מספרים בלי שאלות ובלי מה לסמן.
    """

    def setUp(self):
        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        self.training = Training.objects.create(project=project, name="רענון קיץ")
        self.exam = Exam.objects.create(training=self.training)

        self.question = Question.objects.create(text="מערכת ABS היא?")
        for index in range(4):
            QuestionOption.objects.create(
                question=self.question, text=f"אפשרות {index}",
                is_correct=(index == 1), order=index,
            )

    def test_saving_a_bare_row_fills_the_wording(self):
        """בדיוק מה שהמסך עושה: קישור למאגר, בלי נוסח."""
        from .models import ExamQuestion

        item = ExamQuestion.objects.create(exam=self.exam, question=self.question)

        self.assertEqual(item.text_snapshot, "מערכת ABS היא?")

    def test_saving_a_bare_row_copies_the_options(self):
        from .models import ExamQuestion

        item = ExamQuestion.objects.create(exam=self.exam, question=self.question)

        self.assertEqual(item.options.count(), 4)
        self.assertEqual(item.correct_option.text_snapshot, "אפשרות 1")

    def test_the_order_fills_itself(self):
        from .models import ExamQuestion

        first = ExamQuestion.objects.create(exam=self.exam, question=self.question)
        second = ExamQuestion.objects.create(exam=self.exam, question=self.question)

        self.assertEqual(first.order, 1)
        self.assertEqual(second.order, 2)

    def test_saving_twice_does_not_duplicate_the_options(self):
        from .models import ExamQuestion

        item = ExamQuestion.objects.create(exam=self.exam, question=self.question)
        item.save()
        item.save()

        self.assertEqual(item.options.count(), 4)

    def test_an_edited_wording_is_not_overwritten(self):
        from .models import ExamQuestion

        item = ExamQuestion.objects.create(
            exam=self.exam, question=self.question,
            text_snapshot="נוסח שהותאם למבחן הזה",
        )
        item.save()

        self.assertEqual(item.text_snapshot, "נוסח שהותאם למבחן הזה")

    def test_a_complete_question_is_marked_ready(self):
        from .models import ExamQuestion

        item = ExamQuestion.objects.create(exam=self.exam, question=self.question)

        self.assertTrue(item.is_ready)

    def test_a_question_without_options_is_not_ready(self):
        from .models import ExamQuestion

        item = ExamQuestion.objects.create(exam=self.exam, text_snapshot="שאלה ידנית")

        self.assertFalse(item.is_ready)


class RepairBrokenExamTests(TestCase):
    """הפקודה שמתקנת מבחנים שנבנו לפני התיקון, בלי לבנות אותם מחדש."""

    def setUp(self):
        from .models import ExamOption, ExamQuestion

        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        training = Training.objects.create(project=project, name="רענון קיץ")
        self.exam = Exam.objects.create(training=training)

        self.question = Question.objects.create(text="מהו סדר הפעולות?")
        for index in range(4):
            QuestionOption.objects.create(
                question=self.question, text=f"אפשרות {index}",
                is_correct=(index == 3), order=index,
            )

        # שורה פגומה, בדיוק כפי שנשמרה לפני התיקון
        self.broken = ExamQuestion.objects.create(exam=self.exam, order=1)
        ExamQuestion.objects.filter(pk=self.broken.pk).update(
            question=self.question, text_snapshot=""
        )
        ExamOption.objects.filter(item=self.broken).delete()

    def _repair(self):
        from io import StringIO

        from django.core.management import call_command

        out = StringIO()
        call_command("backfill_exam_questions", stdout=out)
        return out.getvalue()

    def test_it_fills_the_missing_wording(self):
        self._repair()

        self.broken.refresh_from_db()
        self.assertEqual(self.broken.text_snapshot, "מהו סדר הפעולות?")

    def test_it_fills_the_missing_options(self):
        self._repair()

        self.assertEqual(self.broken.options.count(), 4)
        self.assertEqual(self.broken.correct_option.text_snapshot, "אפשרות 3")

    def test_running_it_again_changes_nothing(self):
        self._repair()
        self._repair()

        self.assertEqual(self.broken.options.count(), 4)

    def test_it_reports_a_question_with_no_link_to_the_bank(self):
        from .models import ExamQuestion

        ExamQuestion.objects.create(exam=self.exam, text_snapshot="שאלה ידנית")

        self.assertIn("אינן מקושרות למאגר", self._repair())


class DuplicateKeepsEditedWordingTests(TestCase):
    """שכפול מבחן נושא את הנוסח שהותאם בו, ולא נוסח טרי מהמאגר."""

    def setUp(self):
        customer = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="נהיגה מתקדמת", client=customer)
        self.training = Training.objects.create(project=project, name="רענון קיץ")
        self.exam = Exam.objects.create(training=self.training)

        question = Question.objects.create(text="נוסח מהמאגר")
        for index in range(4):
            QuestionOption.objects.create(
                question=question, text=f"אפשרות {index}",
                is_correct=(index == 0), order=index,
            )
        self.item = self.exam.add_question(question)

        option = self.item.options.first()
        option.text_snapshot = "אפשרות שהותאמה למבחן"
        option.save()

    def test_the_copy_has_exactly_four_options(self):
        later = Training.objects.create(
            project=self.training.project, name="רענון חורף"
        )

        copy = self.exam.duplicate_to(later)

        self.assertEqual(copy.items.first().options.count(), 4)

    def test_the_copy_carries_the_edited_wording(self):
        later = Training.objects.create(
            project=self.training.project, name="רענון חורף"
        )

        copy = self.exam.duplicate_to(later)

        self.assertEqual(
            copy.items.first().options.first().text_snapshot,
            "אפשרות שהותאמה למבחן",
        )


class LinkExpiryTests(ExamFixture):
    """
    הקישור נפתח ל-24 שעות. אחריהן אי אפשר להיבחן, אבל מי שכבר הגיש
    עדיין רואה את התוצאות שלו - זה בדיוק מה שעוברים עליו בכיתה.
    """

    def _expire(self):
        from django.utils import timezone

        self.link.expires_at = timezone.now() - timezone.timedelta(minutes=1)
        self.link.save(update_fields=["expires_at"])

    def test_a_fresh_link_lasts_a_day(self):
        from django.utils import timezone

        hours = (self.link.expires_at - timezone.now()).total_seconds() / 3600

        self.assertAlmostEqual(hours, 24, delta=0.2)

    def test_the_exam_closes_when_the_time_is_up(self):
        self._expire()

        page = self.client.get(f"/e/{self.link.token}/")

        self.assertEqual(page.status_code, 410)
        self.assertContains(page, "המבחן סגור", status_code=410)

    def test_a_late_arrival_gets_an_explanation_and_not_an_error(self):
        self._expire()

        page = self.client.get(f"/e/{self.link.token}/")

        self.assertContains(page, "תוקף הקישור פג", status_code=410)

    def test_nobody_can_start_after_it_closed(self):
        self._expire()

        self.client.post(f"/e/{self.link.token}/", {"full_name": "מאחר"})

        self.assertEqual(self.link.attempts.count(), 0)

    def test_an_unfinished_exam_can_no_longer_be_filled(self):
        self._start("חניך")
        attempt = ExamAttempt.objects.get()
        self._expire()

        page = self.client.get(f"/e/{self.link.token}/t/{attempt.token}/fill/")

        self.assertEqual(page.status_code, 410)

    def test_the_results_stay_open_after_it_closed(self):
        """לכיתה למחרת. אין טעם לחסום מישהו ממה שהוא עצמו כתב."""
        self._start("חניך")
        attempt = ExamAttempt.objects.get()
        data = self._answers_for(attempt, 3)
        data["action"] = "submit"
        self.client.post(f"/e/{self.link.token}/t/{attempt.token}/fill/", data)

        self._expire()
        page = self.client.get(f"/e/{self.link.token}/t/{attempt.token}/")

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "המבחן הוגש")

    def test_a_revoked_link_closes_too(self):
        self.link.is_revoked = True
        self.link.save(update_fields=["is_revoked"])

        page = self.client.get(f"/e/{self.link.token}/")

        self.assertContains(page, "הקישור בוטל", status_code=410)

    def test_extending_the_date_opens_it_again(self):
        from django.utils import timezone

        self._expire()
        self.link.expires_at = timezone.now() + timezone.timedelta(hours=5)
        self.link.save(update_fields=["expires_at"])

        page = self.client.get(f"/e/{self.link.token}/")

        self.assertEqual(page.status_code, 200)
