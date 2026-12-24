"""
מה שהמודל הפיננסי מתחייב עליו.

הבדיקות כאן אינן על חישובים אלא על כללים: שקטגוריה אינה יכולה
לרדת לרמה שלישית, שתנועה במטבע זר חייבת לשאת את השער ששימש להמרה,
ושחשבונית שסכומיה אינם מסתדרים אינה נכנסת. טעות בכלל כזה מתגלה
בדוח חודשים אחר כך, ולכן היא נתפסת כאן.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.utils import IntegrityError
from django.test import TestCase

from apps.finance.models import (
    Category,
    ClassificationRule,
    Direction,
    ExchangeRate,
    Invoice,
    SourceFile,
    SourceKind,
    Transaction,
)


class CategoryStructureTests(TestCase):
    """שתי רמות, ולא שלוש."""

    def setUp(self):
        self.car = Category.objects.get(name="רכב", parent__isnull=True)
        self.fuel = Category.objects.get(name="דלק", parent=self.car)

    def test_the_seeded_tree_has_both_sides_of_the_report(self):
        roots = Category.objects.filter(parent__isnull=True)
        self.assertEqual(roots.filter(kind=Direction.EXPENSE).count(), 5)
        self.assertEqual(roots.filter(kind=Direction.INCOME).count(), 1)

    def test_vehicle_insurance_sits_under_vehicle_not_under_insurance(self):
        """ההחלטה שהתקבלה, מאומתת ולא רק מתועדת."""
        insurance = Category.objects.get(name="ביטוח רכב")
        self.assertEqual(insurance.parent, self.car)

    def test_a_third_level_is_refused(self):
        deep = Category(name="סולר", kind=Direction.EXPENSE, parent=self.fuel)
        with self.assertRaises(ValidationError) as caught:
            deep.full_clean()
        self.assertIn("parent", caught.exception.error_dict)

    def test_a_child_must_match_its_parent_side(self):
        wrong = Category(name="טעות", kind=Direction.INCOME, parent=self.car)
        with self.assertRaises(ValidationError) as caught:
            wrong.full_clean()
        self.assertIn("kind", caught.exception.error_dict)

    def test_a_category_cannot_be_its_own_parent(self):
        self.car.parent = self.car
        with self.assertRaises(ValidationError):
            self.car.full_clean()

    def test_a_parent_cannot_be_demoted_under_another_parent(self):
        flights = Category.objects.get(name="טיסות", parent__isnull=True)
        self.car.parent = flights
        with self.assertRaises(ValidationError) as caught:
            self.car.full_clean()
        self.assertIn("parent", caught.exception.error_dict)

    def test_the_display_name_shows_the_path(self):
        self.assertEqual(str(self.fuel), "רכב / דלק")
        self.assertEqual(str(self.car), "רכב")


class TransactionRulesTests(TestCase):
    """הכללים ששומרים על הדוח."""

    def setUp(self):
        self.fuel = Category.objects.get(name="דלק")
        self.training = Category.objects.get(name="הדרכות")

    def make(self, **kw):
        base = dict(
            occurred_on=date(2026, 5, 14),
            description="תדלוק",
            direction=Direction.EXPENSE,
            amount=Decimal("300.00"),
            amount_ils=Decimal("300.00"),
            category=self.fuel,
        )
        base.update(kw)
        return Transaction(**base)

    def test_a_shekel_transaction_may_not_carry_a_rate(self):
        row = self.make(rate_used=Decimal("3.6"))
        with self.assertRaises(ValidationError) as caught:
            row.full_clean()
        self.assertIn("rate_used", caught.exception.error_dict)

    def test_a_foreign_transaction_must_carry_the_rate_date(self):
        row = self.make(currency="USD", rate_used=Decimal("3.6"),
                        amount_ils=Decimal("1080.00"))
        with self.assertRaises(ValidationError) as caught:
            row.full_clean()
        self.assertIn("rate_date", caught.exception.error_dict)

    def test_a_foreign_transaction_with_a_rate_date_is_accepted(self):
        row = self.make(currency="USD", rate_used=Decimal("3.6"),
                        rate_date=date(2026, 5, 14), amount_ils=Decimal("1080.00"))
        row.full_clean()

    def test_an_exclusion_needs_a_written_reason(self):
        row = self.make(is_excluded=True)
        with self.assertRaises(ValidationError) as caught:
            row.full_clean()
        self.assertIn("excluded_reason", caught.exception.error_dict)

    def test_an_expense_cannot_be_filed_under_an_income_category(self):
        row = self.make(category=self.training)
        with self.assertRaises(ValidationError) as caught:
            row.full_clean()
        self.assertIn("category", caught.exception.error_dict)

    def test_an_unclassified_row_is_allowed(self):
        """לא כל שורה מסווגת מיד. הדוח מציג אותה תחת «ללא סיווג»."""
        self.make(category=None).full_clean()

    def test_only_a_confirmed_unexcluded_row_counts(self):
        waiting = self.make()
        self.assertFalse(waiting.counts_in_report)

        confirmed = self.make(is_confirmed=True)
        self.assertTrue(confirmed.counts_in_report)

        excluded = self.make(is_confirmed=True, is_excluded=True,
                             excluded_reason="חיוב מרוכז, פורט בכרטיס")
        self.assertFalse(excluded.counts_in_report)


class DoubleCountingTests(TestCase):
    """
    החיוב המרוכז של חברת האשראי מופיע פעמיים, ואסור שייספר פעמיים.

    בדף העובר ושב הוא שורה אחת, ובפירוט הכרטיס הוא שלושים שורות.
    השורה המרוכזת מוחרגת, ולכן אינה נכנסת לדוח - אך נשארת גלויה
    כדי שאפשר יהיה להבין מאיפה הגיעה ההחרגה.
    """

    def test_the_aggregate_row_is_excluded_while_the_detail_counts(self):
        bank = SourceFile.objects.create(kind=SourceKind.BANK)
        card = SourceFile.objects.create(kind=SourceKind.CARD)

        aggregate = Transaction.objects.create(
            source_file=bank, occurred_on=date(2026, 5, 2),
            description="חיוב חברת אשראי", direction=Direction.EXPENSE,
            amount=Decimal("1000.00"), amount_ils=Decimal("1000.00"),
            is_confirmed=True, is_excluded=True,
            excluded_reason="פירוט הכרטיס נקלט בנפרד",
        )
        detail = Transaction.objects.create(
            source_file=card, occurred_on=date(2026, 4, 28),
            description="תחנת דלק", direction=Direction.EXPENSE,
            amount=Decimal("1000.00"), amount_ils=Decimal("1000.00"),
            is_confirmed=True,
        )

        counted = [t for t in Transaction.objects.all() if t.counts_in_report]
        self.assertEqual(counted, [detail])
        self.assertIn(aggregate, Transaction.objects.all())


class InvoiceTests(TestCase):
    """חשבונית היא מקור ההכנסה היחיד, ולכן סכומיה חייבים להסתדר."""

    def make(self, **kw):
        base = dict(
            number="159", client_name="לקוח לדוגמה",
            issued_on=date(2026, 5, 1),
            amount_before_vat=Decimal("1000.00"),
            vat_amount=Decimal("180.00"),
            amount_total=Decimal("1180.00"),
        )
        base.update(kw)
        return Invoice(**base)

    def test_a_consistent_invoice_is_accepted(self):
        self.make().full_clean()

    def test_a_total_that_does_not_add_up_is_refused(self):
        bad = self.make(amount_total=Decimal("1500.00"))
        with self.assertRaises(ValidationError) as caught:
            bad.full_clean()
        self.assertIn("amount_total", caught.exception.error_dict)

    def test_rounding_of_a_few_agorot_is_tolerated(self):
        self.make(amount_total=Decimal("1180.03")).full_clean()

    def test_marking_paid_requires_a_payment_date(self):
        bad = self.make(is_paid=True)
        with self.assertRaises(ValidationError) as caught:
            bad.full_clean()
        self.assertIn("paid_on", caught.exception.error_dict)

    def test_payment_cannot_precede_issuing(self):
        bad = self.make(is_paid=True, paid_on=date(2026, 4, 1))
        with self.assertRaises(ValidationError) as caught:
            bad.full_clean()
        self.assertIn("paid_on", caught.exception.error_dict)

    def test_the_same_invoice_number_cannot_be_entered_twice(self):
        self.make().save()
        with self.assertRaises(IntegrityError):
            self.make().save()


class ExchangeRateTests(TestCase):
    """שער אחד למטבע ליום, אחרת שני דוחות יראו מספרים שונים."""

    def test_one_rate_per_currency_per_day(self):
        ExchangeRate.objects.create(
            currency="USD", rate_date=date(2026, 5, 14), rate=Decimal("3.6210"),
        )
        with self.assertRaises(IntegrityError):
            ExchangeRate.objects.create(
                currency="USD", rate_date=date(2026, 5, 14), rate=Decimal("3.7000"),
            )

    def test_two_currencies_may_share_a_day(self):
        ExchangeRate.objects.create(
            currency="USD", rate_date=date(2026, 5, 14), rate=Decimal("3.6210"),
        )
        ExchangeRate.objects.create(
            currency="EUR", rate_date=date(2026, 5, 14), rate=Decimal("3.9450"),
        )
        self.assertEqual(ExchangeRate.objects.count(), 2)


class ClassificationRuleTests(TestCase):
    """הכלל שנלמד מתיקון, ושיחסוך את הסיווג בפעם הבאה."""

    def test_a_rule_points_at_a_category(self):
        fuel = Category.objects.get(name="דלק")
        rule = ClassificationRule.objects.create(pattern="תחנת דלק", category=fuel)
        self.assertEqual(str(rule), "«תחנת דלק» ← רכב / דלק")

    def test_the_same_pattern_cannot_be_defined_twice(self):
        fuel = Category.objects.get(name="דלק")
        office = Category.objects.get(name="משרד וציוד")
        ClassificationRule.objects.create(pattern="פזומט", category=fuel)
        with self.assertRaises(IntegrityError):
            ClassificationRule.objects.create(pattern="פזומט", category=office)


# ------------------------------------------------------- שער הגישה

from apps.core.models import User  # noqa: E402  (אחרי המודלים, לקריאוּת)

FINANCE_SCREENS = [
    "/admin/finance/category/",
    "/admin/finance/sourcefile/",
    "/admin/finance/transaction/",
    "/admin/finance/invoice/",
    "/admin/finance/exchangerate/",
    "/admin/finance/classificationrule/",
]


class FinanceScreensAreGatedTests(TestCase):
    """
    הדרישה שנקבעה: רק מי שסומן במפורש רואה נתונים פיננסיים.

    מנהל-על אינו יוצא מן הכלל. זו סטייה מכוונת מברירת המחדל של
    ג'נגו, והיא נבדקת כאן כדי שלא תתבטל בשוגג בעתיד.
    """

    def setUp(self):
        self.outsider = User.objects.create_superuser(
            username="boss", password="a-long-test-password",
            can_manage_users=True,
        )
        self.owner = User.objects.create_user(
            username="finance", password="a-long-test-password",
            is_staff=True, can_view_finance=True,
        )

    def test_a_superuser_without_the_flag_is_refused_every_screen(self):
        self.client.force_login(self.outsider)
        for url in FINANCE_SCREENS:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_a_superuser_without_the_flag_does_not_see_the_section(self):
        self.client.force_login(self.outsider)
        page = self.client.get("/admin/").content.decode()
        self.assertNotIn("/admin/finance/transaction/", page)

    def test_the_area_owner_opens_every_screen(self):
        self.client.force_login(self.owner)
        for url in FINANCE_SCREENS:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_the_area_owner_sees_the_section_on_the_index(self):
        self.client.force_login(self.owner)
        page = self.client.get("/admin/").content.decode()
        self.assertIn("/admin/finance/transaction/", page)

    def test_a_deactivated_owner_loses_access(self):
        self.owner.is_active = False
        self.owner.save(update_fields=["is_active"])
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(FINANCE_SCREENS[0]).status_code, 302)

    def test_revoking_the_flag_closes_the_screens_immediately(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(FINANCE_SCREENS[2]).status_code, 200)

        self.owner.can_view_finance = False
        self.owner.save(update_fields=["can_view_finance"])
        self.assertEqual(self.client.get(FINANCE_SCREENS[2]).status_code, 403)

    def test_the_add_screen_is_refused_too(self):
        """לא די בהסתרת הרשימה: גם מסך ההוספה חסום בכתובת ישירה."""
        self.client.force_login(self.outsider)
        self.assertEqual(
            self.client.get("/admin/finance/transaction/add/").status_code, 403,
        )
