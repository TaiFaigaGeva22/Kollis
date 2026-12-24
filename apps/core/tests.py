"""
בדיקות למסכי הניהול ולהרשאות.

הרצה:  python manage.py test
"""

import os
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.feedback.models import Criterion
from apps.training.models import Client, Instructor, Project, Training

from .models import Role

User = get_user_model()


class AdminScreensTests(TestCase):
    """כל מסך ניהול חייב להיטען — זו הרשת שתופסת שגיאות הגדרה."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            # הדגל הפיננסי נדרש כאן כי הסריקה עוברת על כל מסך רשום,
            # והמסכים הפיננסיים חסומים בפני מי שאינו מסומן - גם מנהל-על.
            # החסימה עצמה נבדקת ב-apps.finance.
            username="tester", password="a-long-test-password", full_name="בודק",
            can_manage_users=True, can_view_finance=True,
        )
        self.client.force_login(self.admin)

    def test_admin_index_loads(self):
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_branding_and_collapsible_sidebar_are_loaded(self):
        page = self.client.get("/admin/")

        body = page.content.decode()
        self.assertIn("admin/css/kollis.css", body)
        self.assertIn("admin/js/kollis-sidebar.js", body)
        self.assertIn("מערכת קוליס", body)

    def test_the_login_screen_is_branded_too(self):
        self.client.logout()

        body = self.client.get("/admin/login/").content.decode()

        self.assertIn("admin/css/kollis.css", body)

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
        client = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="הכשרת נהגים", client=client)

        self.assertIsNotNone(project.pk)
        self.assertIn("סוג הדרכה", project.missing_fields())
        self.assertIn("מיקום", project.missing_fields())
        self.assertIn("אימונים", project.missing_fields())

    def test_completed_project_reports_nothing_missing(self):
        from datetime import date

        from apps.training.models import TrainingType

        client = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(
            name="הכשרת נהגים",
            client=client,
            training_type=TrainingType.objects.create(name="נהיגת כביש"),
            location="מכללת לדוגמה",
        )
        Training.objects.create(
            project=project, name="מחזור א", start_date=date(2026, 9, 1)
        )

        self.assertEqual(project.missing_fields(), [])

    def test_project_dates_are_derived_from_its_trainings(self):
        """התאריך מוזן באימון בלבד; הפרויקט משתרע מהראשון עד האחרון."""
        from datetime import date

        client = Client.objects.create(name="ארגון לדוגמה")
        project = Project.objects.create(name="הכשרת נהגים", client=client)
        Training.objects.create(
            project=project, name="מחזור א",
            start_date=date(2026, 9, 1), end_date=date(2026, 9, 2),
        )
        Training.objects.create(
            project=project, name="מחזור ב",
            start_date=date(2026, 10, 5), end_date=date(2026, 10, 6),
        )

        self.assertEqual(project.start_date, date(2026, 9, 1))
        self.assertEqual(project.end_date, date(2026, 10, 6))

    def test_a_project_without_trainings_has_no_dates(self):
        client = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=client)

        self.assertIsNone(project.start_date)
        self.assertEqual(project.date_range_display, "")

    def test_a_training_inherits_type_and_location_from_its_project(self):
        from apps.training.models import TrainingType

        client = Client.objects.create(name="לקוח")
        ttype = TrainingType.objects.create(name="נהיגת שטח")
        project = Project.objects.create(
            name="פרויקט", client=client, training_type=ttype, location="מכללת לדוגמה",
        )
        training = Training.objects.create(project=project, name="מחזור א")

        self.assertEqual(training.training_type, ttype)
        self.assertEqual(training.location, "מכללת לדוגמה")


class BootstrapAdminTests(TestCase):
    """
    יצירת המשתמש הראשון ממשתני סביבה, לסביבה שאין בה גישה לטרמינל.
    הפקודה רצה בכל העלאה, ולכן חייבת להיות בטוחה להרצה חוזרת.
    """

    def _run(self, **env):
        from io import StringIO

        from django.core.management import call_command
        from django.test import override_settings

        out = StringIO()
        with mock.patch.dict(os.environ, env, clear=False):
            call_command("bootstrap_admin", stdout=out)
        return out.getvalue()

    def test_creates_the_first_superuser(self):
        self._run(
            BOOTSTRAP_ADMIN_USERNAME="firstadmin",
            BOOTSTRAP_ADMIN_PASSWORD="a-long-bootstrap-password",
        )

        user = User.objects.get(username="firstadmin")
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_staff)
        self.assertTrue(user.check_password("a-long-bootstrap-password"))

    def test_does_nothing_without_environment_variables(self):
        output = self._run(
            BOOTSTRAP_ADMIN_USERNAME="", BOOTSTRAP_ADMIN_PASSWORD=""
        )

        self.assertEqual(User.objects.count(), 0)
        self.assertIn("מדלג", output)

    def test_never_overwrites_the_password_of_an_existing_user(self):
        """שינוי סיסמה מתוך המערכת לא אמור להתבטל בהעלאה הבאה."""
        User.objects.create_superuser(
            username="firstadmin", password="the-password-she-chose-later"
        )

        self._run(
            BOOTSTRAP_ADMIN_USERNAME="firstadmin",
            BOOTSTRAP_ADMIN_PASSWORD="the-old-bootstrap-password",
        )

        user = User.objects.get(username="firstadmin")
        self.assertTrue(user.check_password("the-password-she-chose-later"))
        self.assertFalse(user.check_password("the-old-bootstrap-password"))

    def test_running_twice_creates_only_one_user(self):
        env = {
            "BOOTSTRAP_ADMIN_USERNAME": "firstadmin",
            "BOOTSTRAP_ADMIN_PASSWORD": "a-long-bootstrap-password",
        }
        self._run(**env)
        self._run(**env)

        self.assertEqual(User.objects.filter(username="firstadmin").count(), 1)


class NewUserTests(TestCase):
    """
    יצירת משתמש חדש דרך המסך. הנקודה הרגישה: משתמש שנוצר בלי הרשאת
    כניסה נראה תקין לגמרי ופשוט לא מצליח להתחבר, בלי הסבר.
    """

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="owner", password="a-long-test-password", can_manage_users=True,
        )
        self.client.force_login(self.admin)

    def test_a_user_created_from_the_screen_can_log_in(self):
        self.client.post("/admin/core/user/add/", {
            "username": "newperson",
            "full_name": "עובד חדש",
            "email": "new@example.com",
            "phone": "",
            "password1": "a-long-brand-new-password",
            "password2": "a-long-brand-new-password",
            "role": Role.OPS_MANAGER,
            "is_staff": "on",
        })

        created = User.objects.get(username="newperson")
        self.assertTrue(created.is_staff)

        self.client.logout()
        self.assertTrue(
            self.client.login(
                username="newperson", password="a-long-brand-new-password"
            )
        )
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_the_access_checkbox_is_ticked_by_default_on_the_add_screen(self):
        """
        מדריכים לא מקבלים חשבון, ולכן כל חשבון שנוצר במסך נועד להיכנס.
        התיבה מגיעה מסומנת כדי שלא ייווצר משתמש שלא מצליח להתחבר.

        (בקוד, User.objects.create_user קובע «ללא גישה» במפורש —
        זו התנהגות של Django עצמו וההגדרה כאן לא משנה אותה.)
        """
        page = self.client.get("/admin/core/user/add/")

        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.context["adminform"].form["is_staff"].initial)

    def test_sensitive_permissions_are_off_by_default(self):
        page = self.client.get("/admin/core/user/add/")

        form = page.context["adminform"].form
        self.assertFalse(form["can_view_rates"].initial)
        self.assertFalse(form["can_delete_records"].initial)
        self.assertFalse(form["can_manage_users"].initial)

    def test_a_user_without_access_cannot_log_in(self):
        person = User.objects.create_user(
            username="noaccess", password="a-long-test-password", is_staff=False
        )
        self.client.logout()

        self.client.login(username="noaccess", password="a-long-test-password")

        page = self.client.get("/admin/")
        self.assertNotEqual(page.status_code, 200)
        self.assertFalse(person.is_staff)


class UserManagementPermissionTests(TestCase):
    """
    רק מי שסומן «רשאי לנהל משתמשים» יכול ליצור משתמשים ולשנות הרשאות.
    בלי זה כל מי שנכנס היה יכול להעניק לעצמו כל הרשאה.
    """

    def setUp(self):
        self.owner = User.objects.create_superuser(
            username="owner", password="a-long-test-password", can_manage_users=True,
        )
        self.staff = User.objects.create_user(
            username="ops", password="a-long-test-password",
            is_staff=True, is_superuser=True,
        )

    def test_an_owner_can_open_the_users_screen(self):
        self.client.force_login(self.owner)

        self.assertEqual(self.client.get("/admin/core/user/").status_code, 200)
        self.assertEqual(self.client.get("/admin/core/user/add/").status_code, 200)

    def test_a_superuser_without_the_flag_cannot_reach_the_users_screen(self):
        """גם מנהל-על חסום — אחרת ההגבלה חסרת משמעות."""
        self.client.force_login(self.staff)

        self.assertNotEqual(self.client.get("/admin/core/user/").status_code, 200)
        self.assertNotEqual(self.client.get("/admin/core/user/add/").status_code, 200)

    def test_the_users_screen_is_hidden_from_the_menu(self):
        self.client.force_login(self.staff)

        body = self.client.get("/admin/").content.decode()

        self.assertNotIn("/admin/core/user/", body)

    def test_someone_without_the_flag_cannot_create_a_user(self):
        self.client.force_login(self.staff)
        before = User.objects.count()

        self.client.post("/admin/core/user/add/", {
            "username": "sneaky",
            "password1": "a-long-brand-new-password",
            "password2": "a-long-brand-new-password",
            "role": Role.VIEWER,
            "is_staff": "on",
            "can_manage_users": "on",
        })

        self.assertEqual(User.objects.count(), before)

    def test_the_flag_is_off_by_default(self):
        person = User.objects.create_user(
            username="plain", password="a-long-test-password"
        )

        self.assertFalse(person.can_manage_users)

    def test_the_last_manager_cannot_drop_their_own_permission(self):
        from django.core.exceptions import ValidationError

        self.owner.can_manage_users = False

        with self.assertRaises(ValidationError):
            self.owner.full_clean()

    def test_a_manager_can_step_down_once_another_exists(self):
        User.objects.create_superuser(
            username="second", password="a-long-test-password", can_manage_users=True,
        )

        self.owner.can_manage_users = False
        self.owner.full_clean()   # לא אמור להרים שגיאה
        self.owner.save()

        self.owner.refresh_from_db()
        self.assertFalse(self.owner.can_manage_users)

    def test_the_permission_is_restored_if_nobody_has_it(self):
        """רשת ביטחון: בלי מנהל משתמשים איש לא יכול לתקן הרשאות."""
        from io import StringIO

        from django.core.management import call_command

        User.objects.update(can_manage_users=False)

        call_command("bootstrap_admin", stdout=StringIO())

        self.assertTrue(
            User.objects.filter(can_manage_users=True, is_superuser=True).exists()
        )


class SessionSecurityTests(TestCase):
    """סגירת הדפדפן מנתקת, ואי-פעילות ממושכת מנתקת גם היא."""

    def test_the_session_ends_when_the_browser_closes(self):
        from django.conf import settings

        self.assertTrue(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)

    def test_there_is_an_inactivity_timeout(self):
        from django.conf import settings

        self.assertGreater(settings.SESSION_COOKIE_AGE, 0)
        self.assertLessEqual(settings.SESSION_COOKIE_AGE, 8 * 60 * 60)
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)

    def test_the_login_cookie_is_not_reachable_from_page_scripts(self):
        from django.conf import settings

        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)

    def test_logging_out_really_ends_access(self):
        user = User.objects.create_superuser(
            username="person", password="a-long-test-password"
        )
        self.client.force_login(user)
        self.assertEqual(self.client.get("/admin/").status_code, 200)

        self.client.post("/admin/logout/")

        page = self.client.get("/admin/")
        self.assertNotEqual(page.status_code, 200)


class VisibilityTests(TestCase):
    """
    הדרישה: המערכת נגישה רק למורשים, ולא מופיעה בשום מנוע חיפוש.
    הכתובת ציבורית (המדריכים חייבים להגיע אליה מהשטח), אבל בלי חשבון
    לא נחשף שום מידע.
    """

    def setUp(self):
        self.staff = User.objects.create_superuser(
            username="owner", password="a-long-test-password"
        )
        Client.objects.create(name="ארגון לדוגמה")

    def test_robots_txt_blocks_every_crawler(self):
        page = self.client.get("/robots.txt")

        self.assertEqual(page.status_code, 200)
        body = page.content.decode()
        self.assertIn("User-agent: *", body)
        self.assertIn("Disallow: /", body)

    def test_noindex_header_is_present_everywhere(self):
        for url in ["/robots.txt", "/admin/login/", "/"]:
            with self.subTest(url=url):
                header = self.client.get(url)["X-Robots-Tag"]
                self.assertIn("noindex", header)
                self.assertIn("nofollow", header)

    def test_anonymous_visitor_reaches_only_a_login_screen(self):
        page = self.client.get("/", follow=True)

        self.assertEqual(page.status_code, 200)
        body = page.content.decode()
        # מסך ההתחברות, ולא שום נתון מהמערכת
        self.assertNotIn("ארגון לדוגמה", body)
        self.assertIn("csrfmiddlewaretoken", body)

    def test_anonymous_visitor_cannot_list_any_records(self):
        for url in [
            "/admin/training/client/",
            "/admin/training/instructor/",
            "/admin/feedback/criterion/",
            "/admin/feedback/feedbackresponse/",
            "/admin/core/auditlog/",
        ]:
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertIn(page.status_code, (301, 302))
                self.assertNotIn("ארגון לדוגמה", page.content.decode())

    def test_there_is_no_self_service_signup(self):
        """אין מסלול שבו אדם מבחוץ יוצר לעצמו חשבון."""
        for url in ["/accounts/signup/", "/signup/", "/register/"]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)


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


class DraftRescueTests(TestCase):
    """
    רשת הביטחון מול כיבוי השרת בשכבה החינמית: דופק שמונע ממנו
    להירדם, וטיוטה מקומית בדפדפן שאפשר לשחזר.
    """

    def test_the_heartbeat_answers_without_a_login(self):
        """הדופק פועל גם מהטופס של המדריך, שאין בו התחברות."""
        answer = self.client.get("/ping/")

        self.assertEqual(answer.status_code, 204)
        self.assertEqual(answer["Cache-Control"], "no-store")

    def test_the_heartbeat_does_not_touch_the_database(self):
        from django.db import connection

        with self.assertNumQueries(0, using=connection.alias):
            self.client.get("/ping/")

    def test_the_login_screen_is_left_out(self):
        """
        אין להציע שחזור טיוטה למסך כניסה, ואין לשמור ממנו שם משתמש.
        הסימן שהסקריפט מזהה לפיו חייב להישאר בדף.
        """
        body = self.client.get("/admin/login/").content.decode()

        self.assertIn('id="login-form"', body)

    def test_the_instructor_form_carries_the_rescue(self):
        """המסך שממולא בשטח הוא החשוף ביותר לניתוק באמצע."""
        from apps.feedback.models import FeedbackAssignment, FeedbackForm
        from apps.training.models import Enrollment, Trainee

        client = Client.objects.create(name="לקוח")
        project = Project.objects.create(name="פרויקט", client=client)
        training = Training.objects.create(project=project, name="אימון")
        form = FeedbackForm.objects.create(training=training)
        form.add_criterion(Criterion.objects.create(title="קריטריון"), order=1)
        assignment = FeedbackAssignment.objects.create(
            form=form, instructor=Instructor.objects.create(full_name="מדריך")
        )
        enrollment = Enrollment.objects.create(
            training=training, trainee=Trainee.objects.create(full_name="חניך"), serial=1
        )

        body = self.client.get(
            f"/f/{assignment.token}/t/{enrollment.pk}/"
        ).content.decode()

        self.assertIn("data-rescue", body)
        self.assertIn("kollis-rescue.js", body)


class FinanceAccessTests(TestCase):
    """
    גישה לנתונים פיננסיים נפרדת מכל שאר ההרשאות.

    שני סימונים: הצפייה עצמה, והזכות לקבוע מי צופה. בעל התחום
    שולט ברשימה בלי לקבל שליטה על כלל המשתמשים.
    """

    def setUp(self):
        self.owner = User.objects.create_superuser(
            username="בעלים", password="a-long-test-password",
            can_manage_users=True,
        )
        self.finance = User.objects.create_user(
            username="עידן", password="a-long-test-password",
            can_view_finance=True, can_manage_finance_access=True,
        )

    def test_a_superuser_does_not_see_finance_by_default(self):
        """זו הנקודה: מנהל-על אינו עוקף את ההרשאה הפיננסית."""
        self.assertTrue(self.owner.is_superuser)
        self.assertFalse(self.owner.sees_finance)

    def test_the_marked_user_sees_finance(self):
        self.assertTrue(self.finance.sees_finance)

    def test_an_inactive_user_sees_nothing(self):
        self.finance.is_active = False
        self.finance.save()

        self.assertFalse(self.finance.sees_finance)

    def test_the_owner_of_the_area_can_grant_access(self):
        helper = User.objects.create_user(
            username="תאי", password="a-long-test-password"
        )
        helper.can_view_finance = True
        helper.save()

        self.assertTrue(User.objects.get(pk=helper.pk).sees_finance)

    def test_he_can_take_it_away_again(self):
        helper = User.objects.create_user(
            username="תאי", password="a-long-test-password",
            can_view_finance=True,
        )
        helper.can_view_finance = False
        helper.save()

        self.assertFalse(User.objects.get(pk=helper.pk).sees_finance)

    def test_the_last_finance_manager_cannot_be_removed(self):
        from django.core.exceptions import ValidationError

        self.finance.can_manage_finance_access = False

        with self.assertRaises(ValidationError):
            self.finance.full_clean()

    def test_one_manager_can_step_down_when_another_exists(self):
        User.objects.create_user(
            username="מחליף", password="a-long-test-password",
            can_manage_finance_access=True,
        )
        self.finance.can_manage_finance_access = False

        self.finance.full_clean()      # לא אמור להרים שגיאה


class FinanceFieldsAreLockedTests(TestCase):
    """רק מי שרשאי לקבוע גישה פיננסית יכול לשנות את הסימונים."""

    def setUp(self):
        self.manager = User.objects.create_superuser(
            username="עידן", password="a-long-test-password",
            can_manage_users=True, can_view_finance=True,
            can_manage_finance_access=True,
        )
        self.other = User.objects.create_superuser(
            username="זיו", password="a-long-test-password",
            can_manage_users=True,
        )

    def _readonly_for(self, user):
        from django.contrib.admin.sites import site
        from django.test import RequestFactory

        from .models import User as UserModel

        request = RequestFactory().get("/")
        request.user = user
        return site._registry[UserModel].get_readonly_fields(request)

    def test_the_area_owner_can_edit_them(self):
        readonly = self._readonly_for(self.manager)

        self.assertNotIn("can_view_finance", readonly)

    def test_another_user_manager_cannot(self):
        """מנהל משתמשים לא יעניק לעצמו גישה לנתוני החברה."""
        readonly = self._readonly_for(self.other)

        self.assertIn("can_view_finance", readonly)
        self.assertIn("can_manage_finance_access", readonly)


class FirstFinanceOwnerTests(TestCase):
    """
    חלון המינוי הראשון, ולמה הוא קיים.

    רק בעל ההרשאה הפיננסית יכול להעניק אותה. כשאין אף אחד כזה, אין
    דרך למנות את הראשון - מעגל סגור שהיה חוסם את המודול כולו. לכן
    מנהל משתמשים רשאי למנות את הראשון, והחלון נסגר מעצמו מיד אחר כך.
    """

    def setUp(self):
        self.user_manager = User.objects.create_superuser(
            username="זיו", password="a-long-test-password",
            can_manage_users=True,
        )
        self.plain = User.objects.create_user(
            username="עובד", password="a-long-test-password", is_staff=True,
        )

    def _readonly_for(self, user):
        from django.contrib.admin.sites import site
        from django.test import RequestFactory

        from .models import User as UserModel

        request = RequestFactory().get("/")
        request.user = user
        return site._registry[UserModel].get_readonly_fields(request)

    def test_with_nobody_appointed_a_user_manager_may_appoint_the_first(self):
        readonly = self._readonly_for(self.user_manager)

        self.assertNotIn("can_manage_finance_access", readonly)
        self.assertNotIn("can_view_finance", readonly)

    def test_someone_who_cannot_manage_users_still_may_not(self):
        """החלון פתוח למנהל משתמשים בלבד, לא לכל עובד."""
        readonly = self._readonly_for(self.plain)

        self.assertIn("can_manage_finance_access", readonly)
        self.assertIn("can_view_finance", readonly)

    def test_the_window_closes_once_an_owner_exists(self):
        self.assertNotIn(
            "can_manage_finance_access", self._readonly_for(self.user_manager),
        )

        User.objects.create_user(
            username="עידן", password="a-long-test-password", is_staff=True,
            can_view_finance=True, can_manage_finance_access=True,
        )

        self.assertIn(
            "can_manage_finance_access", self._readonly_for(self.user_manager),
        )

    def test_an_inactive_owner_does_not_hold_the_window_shut(self):
        """
        בעל תחום שהמשתמש שלו כובה אינו יכול להעניק דבר, ולכן אסור
        שהוא ייחשב כבעל תחום - אחרת המערכת הייתה ננעלת.
        """
        User.objects.create_user(
            username="עזב", password="a-long-test-password", is_staff=False,
            is_active=False, can_manage_finance_access=True,
        )

        self.assertNotIn(
            "can_manage_finance_access", self._readonly_for(self.user_manager),
        )


class NavigationGroupingTests(TestCase):
    """
    דף הבית ותפריט הצד נבנים משישה מקטעים.

    החלוקה הזו היא העבודה עצמה ולא מבנה הקוד, ולכן היא נבדקת: מסך
    שיתווסף בעתיד ולא ישובץ לאף מקטע אסור שייעלם, ומסך שהוסתר אסור
    שיחזור בשקט.
    """

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="nav", password="a-long-test-password",
            can_manage_users=True, can_view_finance=True,
        )
        self.client.force_login(self.admin)

    def _sections(self):
        from django.contrib import admin
        from django.test import RequestFactory

        request = RequestFactory().get("/admin/")
        request.user = self.admin
        return admin.site.get_app_list(request)

    def test_the_home_page_shows_exactly_the_six_areas(self):
        names = [section["name"] for section in self._sections()]

        self.assertEqual(names, [
            "אימונים ולקוחות", "משובים", "מבחנים",
            "סיכומים ותעודות", "כספים", "הגדרות",
        ])

    def test_child_tables_are_not_listed(self):
        """שיבוצי מדריכים נערכים בתוך האימון, ואין סיבה שיתפסו שורה."""
        listed = {
            model["object_name"]
            for section in self._sections() for model in section["models"]
        }

        self.assertNotIn("TrainingAssignment", listed)
        self.assertNotIn("ExamQuestion", listed)
        self.assertNotIn("FeedbackAssignment", listed)

    def test_nothing_disappears_without_being_listed_somewhere(self):
        """
        מודל שלא שובץ לאף מקטע נספח ל«הגדרות».

        בלי זה, מודל חדש היה נעלם מהמערכת עד שמישהו היה נזכר לעדכן
        את קובץ הניווט - והיעלמות שקטה היא בדיוק מה שקשה לאתר.
        """
        from django.contrib import admin
        from django.test import RequestFactory

        from .navigation import HIDDEN

        request = RequestFactory().get("/admin/")
        request.user = self.admin

        # מה שממשק הניהול עצמו היה מציג, לפני הקיבוץ שלנו
        original = admin.AdminSite.get_app_list(admin.site, request)
        expected = {
            f'{app["app_label"]}.{model["object_name"].lower()}'
            for app in original for model in app["models"]
        } - HIDDEN

        # הדשבורד אינו טבלה ולכן אינו חלק מהספירה: הוא נוסף לתפריט ידנית.
        listed = {
            model["admin_url"]
            for section in self._sections() for model in section["models"]
            if model["object_name"] != "FinanceDashboard"
        }

        self.assertEqual(len(listed), len(expected))

    def test_the_dashboard_sits_at_the_top_of_the_finance_section(self):
        """
        הדשבורד הוא המסך שנכנסים אליו, ולכן הוא ראשון - לא אחרי
        שש טבלאות שאיש אינו פותח ביום רגיל.
        """
        self.admin.can_view_finance = True
        self.admin.save(update_fields=["can_view_finance"])

        finance = next(s for s in self._sections() if s["name"] == "כספים")

        self.assertEqual(finance["models"][0]["name"], "דשבורד")
        self.assertEqual(finance["models"][0]["admin_url"], "/finance/")

    def test_the_finance_area_is_absent_for_someone_without_the_flag(self):
        plain = User.objects.create_superuser(
            username="nofinance", password="a-long-test-password",
            can_manage_users=True,
        )
        self.client.force_login(plain)

        page = self.client.get("/admin/").content.decode()

        self.assertNotIn("/admin/finance/transaction/", page)

    def test_the_home_page_carries_the_logo(self):
        page = self.client.get("/admin/").content.decode()

        self.assertIn("kollis-logo.svg", page)
        self.assertIn("kollis-welcome", page)

    def test_the_home_page_does_not_repeat_the_menu_in_the_middle(self):
        """
        רשימת המסכים הופיעה גם באמצע וגם בסרגל.

        שתי דרכים לאותו דבר מאריכות את המסך בלי להוסיף לו, ולכן
        האמצע נשאר ללוגו בלבד והניווט נעשה מהסרגל.
        """
        page = self.client.get("/admin/").content.decode()
        middle = page.split('id="nav-sidebar"')[0]

        self.assertNotIn('id="content-main"', middle)

    def test_the_sidebar_is_present_on_the_home_page_too(self):
        """
        ממשק הניהול מסיר את תפריט הצד דווקא בדף הבית.

        התוצאה היא שני אופני ניווט שונים לאותו דבר, ולכן הוא הוחזר.
        """
        page = self.client.get("/admin/").content.decode()

        self.assertIn('id="nav-sidebar"', page)


class LoginScreenTests(TestCase):
    """מסך ההתחברות עומד בפני עצמו, ולכן הוא נבדק בנפרד."""

    def test_the_login_screen_shows_the_logo_and_both_fields(self):
        page = self.client.get("/admin/login/").content.decode()

        self.assertIn("kollis-logo.svg", page)
        self.assertIn('name="username"', page)
        self.assertIn('name="password"', page)

    def test_it_does_not_leak_the_admin_chrome_to_a_stranger(self):
        """מי שעוד לא נכנס אינו צריך תפריט, ואינו אמור לראות אותו."""
        page = self.client.get("/admin/login/").content.decode()

        self.assertNotIn('id="nav-sidebar"', page)

    def test_a_wrong_password_says_so_without_revealing_which_part_was_wrong(self):
        User.objects.create_user(
            username="someone", password="a-long-test-password", is_staff=True,
        )

        page = self.client.post("/admin/login/", {
            "username": "someone", "password": "wrong-password",
        }).content.decode()

        self.assertIn("שם המשתמש או הסיסמה אינם נכונים", page)
