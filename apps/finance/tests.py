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
from unittest import mock

from django.core.exceptions import ValidationError
from django.db.utils import IntegrityError
from django.core.management import call_command
from django.test import TestCase

from apps.finance.models import (
    Category,
    ClassificationRule,
    Direction,
    ExchangeRate,
    Invoice,
    NoRateForTheDay,
    SourceFile,
    SourceKind,
    SourceStatus,
    Transaction,
)


class CategoryStructureTests(TestCase):
    """שתי רמות, ולא שלוש."""

    def setUp(self):
        self.car = Category.objects.get(name="רכב", parent__isnull=True)
        self.fuel = Category.objects.get(name="דלק", parent=self.car)

    def test_the_seeded_tree_has_both_sides_of_the_report(self):
        """
        הקטגוריות הראשיות, בשמן ולא במספרן.

        מספר לבדו אינו אומר אם נוספה הקטגוריה הנכונה. «אש"ל וכיבוד»
        ו«רפואה ובריאות» נוספו אחרי שקליטה אמיתית הראתה שרוב השורות
        שלא סווגו הגיעו מהענפים האלה.
        """
        roots = Category.objects.filter(parent__isnull=True)

        self.assertEqual(
            set(roots.filter(kind=Direction.EXPENSE).values_list("name", flat=True)),
            {"רכב", "מדריכים", "שוטפות", "טיסות", "ביטוחים",
             'אש"ל וכיבוד', "רפואה ובריאות"},
        )
        self.assertEqual(
            set(roots.filter(kind=Direction.INCOME).values_list("name", flat=True)),
            {"הכנסות"},
        )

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
        # מסך הטעינה הוא הכניסה למקטע; התנועות ירדו מהתפריט בכוונה.
        self.assertIn("/admin/finance/sourcefile/", page)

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


# ------------------------------------------------------- קריאת קבצים

import io as _io  # noqa: E402
from datetime import timedelta  # noqa: E402

import tempfile  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.test import override_settings  # noqa: E402

from apps.finance.ingest import IngestError, ingest  # noqa: E402
from apps.finance import classify  # noqa: E402
from apps.finance import invoice_reader  # noqa: E402
from pathlib import Path  # noqa: E402


def workbook_bytes(header_offset: int, header: list, rows: list) -> bytes:
    """בונה קובץ אקסל בזיכרון, בלי לשמור דבר לדיסק."""
    import openpyxl

    book = openpyxl.Workbook()
    sheet = book.active
    for _ in range(header_offset):
        sheet.append([])
    sheet.append(header)
    for row in rows:
        sheet.append(row)

    buffer = _io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


BANK_HEADER = ["תאריך", "קוד פעולה", "הפעולה", "פרטים", "אסמכתא",
               "צרור", "חובה", "זכות", 'יתרה בש"ח', "הערה"]

# הכותרות בקובץ הכרטיס מגיעות עם ירידת שורה בתוכן
CARD_HEADER = ["תאריך\nעסקה", "שם בית עסק", "סכום\nעסקה", "סכום\nחיוב",
               "סוג\nעסקה", "ענף", "הערות"]


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="kollis-test-media-"))
class IngestFixture(TestCase):
    """
    כל בדיקת קליטה כותבת לתיקייה זמנית.

    בלי זה הבדיקות היו משאירות קבצים בתיקיית הקבצים האמיתית, ושם
    יושבים דפי בנק. בדיקה לא נוגעת בנתונים אמיתיים.
    """

    def bank_file(self, rows, offset=4):
        return SimpleUploadedFile(
            "bank.xlsx", workbook_bytes(offset, BANK_HEADER, rows),
            content_type="application/vnd.ms-excel",
        )

    def card_file(self, rows, offset=4):
        return SimpleUploadedFile(
            "card.xlsx", workbook_bytes(offset, CARD_HEADER, rows),
            content_type="application/vnd.ms-excel",
        )

    def source(self, kind, upload):
        source = SourceFile(kind=kind, original_name=upload.name)
        source.upload = upload
        source.save()
        return source

    def tearDown(self):
        for source in SourceFile.objects.all():
            if source.upload:
                source.upload.delete(save=False)


class BankFileTests(IngestFixture):
    """דף העובר ושב: חובה מול זכות קובעים את הכיוון."""

    def setUp(self):
        rows = [
            ["10/02/2026", 55, "תחנת דלק", "תדלוק", "ref-1", "", 300, "", 9700, ""],
            ["09/02/2026", 12, "העברה מלקוח", "", "ref-2", "", "", 5000, 14700, "הערה"],
        ]
        self.source = self.source(SourceKind.BANK, self.bank_file(rows))
        self.result = ingest(self.source)

    def test_a_debit_becomes_an_expense_and_a_credit_an_income(self):
        expense = Transaction.objects.get(direction=Direction.EXPENSE)
        income = Transaction.objects.get(direction=Direction.INCOME)

        self.assertEqual(expense.amount_ils, Decimal("300.00"))
        self.assertEqual(income.amount_ils, Decimal("5000.00"))

    def test_the_running_balance_is_kept_for_the_balance_chart(self):
        expense = Transaction.objects.get(direction=Direction.EXPENSE)
        self.assertEqual(expense.balance_after, Decimal("9700.00"))

    def test_the_reference_and_detail_survive(self):
        expense = Transaction.objects.get(direction=Direction.EXPENSE)
        self.assertEqual(expense.reference, "ref-1")
        self.assertIn("תדלוק", expense.description)

    def test_the_period_is_taken_from_the_rows_themselves(self):
        self.source.refresh_from_db()
        self.assertEqual(self.source.period_start, date(2026, 2, 9))
        self.assertEqual(self.source.period_end, date(2026, 2, 10))

    def test_the_rows_enter_the_report_without_a_second_step(self):
        """
        קריאת עמודות לפי שם אינה ניחוש, והדרישה לאשר מאות שורות ביד
        הייתה עבודה בלי תמורה. מה שדורש שיקול דעת הוא הסיווג.
        """
        self.assertEqual(Transaction.objects.filter(is_confirmed=True).count(), 2)
        self.assertEqual(self.source.awaiting_confirmation, 0)

    def test_a_row_can_still_be_taken_out_of_the_report(self):
        """האוטומט אינו סוף פסוק: אפשר להסיר שורה ביד."""
        row = Transaction.objects.first()
        row.is_confirmed = False
        row.save(update_fields=["is_confirmed"])

        self.source.refresh_from_db()
        self.assertEqual(self.source.awaiting_confirmation, 1)

    def test_the_file_is_marked_as_read(self):
        self.source.refresh_from_db()
        self.assertEqual(self.source.status, SourceStatus.CONFIRMED)
        self.assertEqual(self.source.rows_read, 2)


class HeaderDetectionTests(IngestFixture):
    """
    הכותרות מזוהות לפי שמן.

    הבנק מתחיל את הטבלה בשורה החמישית היום. אם מחר יתווסף שם משפט,
    קריאה לפי מספר שורה הייתה נשברת בשקט - וזה בדיוק מה שאסור.
    """

    def test_a_table_that_starts_lower_down_is_still_found(self):
        rows = [["10/02/2026", 55, "תחנת דלק", "", "", "", 300, "", 9700, ""]]
        source = self.source(SourceKind.BANK, self.bank_file(rows, offset=11))

        ingest(source)

        self.assertEqual(Transaction.objects.count(), 1)

    def test_a_file_without_the_expected_columns_is_refused_clearly(self):
        upload = SimpleUploadedFile(
            "wrong.xlsx",
            workbook_bytes(0, ["משהו", "אחר"], [["א", "ב"]]),
            content_type="application/vnd.ms-excel",
        )
        source = self.source(SourceKind.BANK, upload)

        with self.assertRaises(IngestError) as caught:
            ingest(source)
        self.assertIn("שורת כותרות", str(caught.exception))

    def test_blank_and_total_rows_are_skipped(self):
        rows = [
            ["10/02/2026", 55, "תחנת דלק", "", "", "", 300, "", 9700, ""],
            ["", "", "סך הכל", "", "", "", "", "", "", ""],
            [None, None, None, None, None, None, None, None, None, None],
        ]
        source = self.source(SourceKind.BANK, self.bank_file(rows))

        ingest(source)

        self.assertEqual(Transaction.objects.count(), 1)


class CardFileTests(IngestFixture):
    """פירוט הכרטיס: חברת האשראי כבר המירה מטבע, והיא גם מרמזת על הענף."""

    def setUp(self):
        rows = [
            ["06/01/2026", "חניון עזריאלי", 42, 42, "רגילה", "", ""],
            ["05/01/2026", "חנות בחו\"ל", 20, 74.5, "רגילה", "ציוד ומשרד", ""],
        ]
        self.source = self.source(SourceKind.CARD, self.card_file(rows))
        ingest(self.source)

    def test_every_card_row_is_an_expense(self):
        self.assertEqual(
            Transaction.objects.filter(direction=Direction.EXPENSE).count(), 2,
        )

    def test_the_charged_amount_is_the_one_that_counts(self):
        """סכום החיוב הוא מה שירד מהחשבון, ולכן הוא שנכנס לדוח."""
        foreign = Transaction.objects.get(merchant="חנות בחו\"ל")
        self.assertEqual(foreign.amount_ils, Decimal("74.50"))

    def test_the_original_amount_is_kept_as_a_note_not_invented_as_a_currency(self):
        """הקובץ אינו אומר באיזה מטבע בוצעה העסקה, ולכן לא נמציא אחד."""
        foreign = Transaction.objects.get(merchant="חנות בחו\"ל")
        self.assertEqual(foreign.currency, "ILS")
        self.assertIn("20", foreign.notes)

    def test_the_issuer_sector_is_kept_as_a_hint(self):
        foreign = Transaction.objects.get(merchant="חנות בחו\"ל")
        self.assertEqual(foreign.issuer_sector, "ציוד ומשרד")


class RereadingTests(IngestFixture):
    """קריאה חוזרת של אותו קובץ אינה משכפלת אותו."""

    def test_reading_the_same_file_twice_creates_nothing_new(self):
        rows = [["10/02/2026", 55, "תחנת דלק", "", "", "", 300, "", 9700, ""]]
        source = self.source(SourceKind.BANK, self.bank_file(rows))

        ingest(source)
        second = ingest(source)

        self.assertEqual(Transaction.objects.count(), 1)
        self.assertEqual(second.created, 0)
        self.assertEqual(second.skipped, 1)


class CardChargeExclusionTests(IngestFixture):
    """
    החיוב המרוכז מוחרג רק כשיש ממה להחריג.

    אם פירוט הכרטיס טרם נקלט, השורה המרוכזת היא ההוצאה היחידה
    הידועה, והחרגתה הייתה מעלימה את הכסף מהדוח.
    """

    BANK_ROWS = [["10/02/2026", 55, "כאל", "", "", "", 1000, "", 9000, ""]]

    def test_without_a_card_statement_the_aggregate_row_still_counts(self):
        source = self.source(SourceKind.BANK, self.bank_file(self.BANK_ROWS))

        result = ingest(source)

        row = Transaction.objects.get()
        self.assertFalse(row.is_excluded)
        self.assertEqual(result.excluded, 0)
        self.assertIn("לא נקלט פירוט כרטיס", source.parse_notes)

    def test_with_a_card_statement_the_aggregate_row_is_excluded(self):
        card_rows = [["06/01/2026", "חניון עזריאלי", 1000, 1000, "רגילה", "", ""]]
        self.source(SourceKind.CARD, self.card_file(card_rows))
        ingest(SourceFile.objects.get(kind=SourceKind.CARD))

        bank = self.source(SourceKind.BANK, self.bank_file(self.BANK_ROWS))
        ingest(bank)

        aggregate = Transaction.objects.get(merchant="כאל")
        self.assertTrue(aggregate.is_excluded)
        self.assertIn("פעמיים", bank.parse_notes)

    def test_an_old_card_statement_does_not_excuse_a_distant_charge(self):
        """פירוט של לפני חצי שנה אינו מסביר חיוב של החודש."""
        card_rows = [["06/01/2025", "חניון עזריאלי", 1000, 1000, "רגילה", "", ""]]
        self.source(SourceKind.CARD, self.card_file(card_rows))
        ingest(SourceFile.objects.get(kind=SourceKind.CARD))

        bank = self.source(SourceKind.BANK, self.bank_file(self.BANK_ROWS))
        ingest(bank)

        self.assertFalse(Transaction.objects.get(merchant="כאל").is_excluded)


class AutomaticClassificationTests(IngestFixture):
    """הסיווג שנלמד מתיקון, מוחל על הקובץ הבא."""

    def test_a_learned_rule_classifies_the_row_on_arrival(self):
        fuel = Category.objects.get(name="דלק")
        ClassificationRule.objects.create(pattern="תחנת דלק", category=fuel)

        rows = [["10/02/2026", 55, "תחנת דלק פז", "", "", "", 300, "", 9700, ""]]
        source = self.source(SourceKind.BANK, self.bank_file(rows))
        ingest(source)

        self.assertEqual(Transaction.objects.get().category, fuel)

    def test_the_more_specific_rule_wins(self):
        """«תחנת דלק פז» גובר על «פז», אחרת כלל רחב בולע את המדויק."""
        fuel = Category.objects.get(name="דלק")
        office = Category.objects.get(name="משרד וציוד")
        ClassificationRule.objects.create(pattern="פז", category=office)
        ClassificationRule.objects.create(pattern="תחנת דלק פז", category=fuel)

        rows = [["10/02/2026", 55, "תחנת דלק פז", "", "", "", 300, "", 9700, ""]]
        source = self.source(SourceKind.BANK, self.bank_file(rows))
        ingest(source)

        self.assertEqual(Transaction.objects.get().category, fuel)

    def test_an_unmatched_row_stays_unclassified_rather_than_guessed(self):
        rows = [["10/02/2026", 55, "משהו חדש", "", "", "", 300, "", 9700, ""]]
        source = self.source(SourceKind.BANK, self.bank_file(rows))
        ingest(source)

        self.assertIsNone(Transaction.objects.get().category)


class UnsupportedKindTests(IngestFixture):
    """חשבונית אינה נקראת בדרך הזו, והשגיאה אומרת זאת."""

    def test_an_invoice_file_is_refused_with_a_clear_reason(self):
        upload = SimpleUploadedFile("x.xlsx", workbook_bytes(0, ["א"], [["ב"]]))
        source = self.source(SourceKind.INVOICE, upload)

        with self.assertRaises(IngestError) as caught:
            ingest(source)
        self.assertIn("עובר ושב", str(caught.exception))


# ------------------------------------------------------- הדשבורד

from apps.core.pdf import static_data_uri  # noqa: E402
from apps.finance import rates as rates_module  # noqa: E402
from apps.finance import reporting  # noqa: E402


def expense(day: date, amount: str, category=None, **kw):
    base = dict(
        occurred_on=day, description=kw.pop("description", "הוצאה"),
        direction=Direction.EXPENSE, amount=Decimal(amount),
        amount_ils=Decimal(amount), category=category, is_confirmed=True,
    )
    base.update(kw)
    return Transaction.objects.create(**base)


def income(day: date, amount: str, category=None, **kw):
    base = dict(
        occurred_on=day, description=kw.pop("description", "הכנסה"),
        direction=Direction.INCOME, amount=Decimal(amount),
        amount_ils=Decimal(amount), category=category, is_confirmed=True,
    )
    base.update(kw)
    return Transaction.objects.create(**base)


class WhatCountsInTheReportTests(TestCase):
    """
    הכלל שעליו נשען כל מספר בדשבורד.

    אם שורה שלא אושרה הייתה נספרת, כל הדוח היה משקר - ודווקא בשקט,
    כי המספר עדיין נראה סביר.
    """

    def setUp(self):
        self.fuel = Category.objects.get(name="דלק")

    def test_only_confirmed_unexcluded_rows_are_counted(self):
        expense(date(2026, 5, 3), "100", self.fuel)
        expense(date(2026, 5, 4), "200", self.fuel, is_confirmed=False)
        expense(date(2026, 5, 5), "400", self.fuel,
                is_excluded=True, excluded_reason="חיוב מרוכז")

        figures = reporting.totals(date(2026, 5, 1), date(2026, 5, 31))

        self.assertEqual(figures.expense, Decimal("100"))

    def test_a_deleted_row_leaves_the_report(self):
        row = expense(date(2026, 5, 3), "100", self.fuel)
        row.delete()

        figures = reporting.totals(date(2026, 5, 1), date(2026, 5, 31))

        self.assertEqual(figures.expense, ZERO_DEC)

    def test_rows_outside_the_period_are_not_counted(self):
        expense(date(2026, 4, 30), "100", self.fuel)
        expense(date(2026, 6, 1), "100", self.fuel)

        figures = reporting.totals(date(2026, 5, 1), date(2026, 5, 31))

        self.assertEqual(figures.expense, ZERO_DEC)

    def test_profit_and_margin(self):
        income(date(2026, 5, 2), "1000")
        expense(date(2026, 5, 3), "250", self.fuel)

        figures = reporting.totals(date(2026, 5, 1), date(2026, 5, 31))

        self.assertEqual(figures.profit, Decimal("750"))
        self.assertEqual(figures.margin, Decimal("75.0"))

    def test_margin_without_income_is_zero_and_not_an_error(self):
        expense(date(2026, 5, 3), "250", self.fuel)

        self.assertEqual(
            reporting.totals(date(2026, 5, 1), date(2026, 5, 31)).margin, ZERO_DEC,
        )


ZERO_DEC = Decimal("0.00")


class BreakdownTests(TestCase):
    """הפילוח מראה חמש קבוצות, ולא עשרים תת-קטגוריות."""

    def setUp(self):
        self.fuel = Category.objects.get(name="דלק")
        self.insurance = Category.objects.get(name="ביטוח רכב")
        self.salary = Category.objects.get(name="שכר מדריכים")

    def test_subcategories_are_counted_under_their_parent(self):
        expense(date(2026, 5, 2), "300", self.fuel)
        expense(date(2026, 5, 3), "700", self.insurance)

        slices = reporting.expense_breakdown(date(2026, 5, 1), date(2026, 5, 31))

        self.assertEqual([s.name for s in slices], ["רכב"])
        self.assertEqual(slices[0].amount, Decimal("1000"))

    def test_unclassified_money_is_shown_and_not_dropped(self):
        """
        תנועה שלא סווגה חייבת להופיע.

        אחרת הסכום בפילוח קטן מההוצאות שבסיכום, ואיש לא יידע למה.
        """
        expense(date(2026, 5, 2), "300", self.fuel)
        expense(date(2026, 5, 3), "200", None)

        slices = reporting.expense_breakdown(date(2026, 5, 1), date(2026, 5, 31))
        names = [s.name for s in slices]

        self.assertIn("ללא סיווג", names)
        self.assertEqual(sum(s.amount for s in slices), Decimal("500"))

    def test_the_slices_are_ordered_from_largest(self):
        expense(date(2026, 5, 2), "300", self.fuel)
        expense(date(2026, 5, 3), "900", self.salary)

        slices = reporting.expense_breakdown(date(2026, 5, 1), date(2026, 5, 31))

        self.assertEqual([s.name for s in slices], ["מדריכים", "רכב"])

    def test_the_shares_add_up_to_a_hundred(self):
        expense(date(2026, 5, 2), "250", self.fuel)
        expense(date(2026, 5, 3), "750", self.salary)

        slices = reporting.expense_breakdown(date(2026, 5, 1), date(2026, 5, 31))

        self.assertEqual(sum(s.share for s in slices), Decimal("100.0"))


class MonthlySeriesTests(TestCase):
    """חודש ריק אינו מדולג."""

    def test_a_month_without_movement_appears_as_zero(self):
        """
        דילוג היה מצמיד שני חודשים רחוקים בגרף, והמגמה שמשתמעת
        מהצמדה כזו פשוט אינה נכונה.
        """
        income(date(2026, 1, 5), "1000")
        income(date(2026, 3, 5), "1000")

        points = reporting.monthly_series(date(2026, 1, 1), date(2026, 3, 31))

        self.assertEqual(len(points), 3)
        self.assertEqual(points[1].income, ZERO_DEC)

    def test_the_series_crosses_a_year_boundary(self):
        points = reporting.monthly_series(date(2025, 11, 1), date(2026, 2, 28))

        self.assertEqual(
            [(p.month.year, p.month.month) for p in points],
            [(2025, 11), (2025, 12), (2026, 1), (2026, 2)],
        )

    def test_the_cumulative_line_adds_up_month_by_month(self):
        income(date(2026, 1, 5), "1000")
        income(date(2026, 2, 5), "500")
        expense(date(2026, 2, 6), "200")

        points = reporting.monthly_series(date(2026, 1, 1), date(2026, 2, 28))
        running = reporting.cumulative_profit(points)

        self.assertEqual(running, [Decimal("1000"), Decimal("1300")])


class RecurringTests(TestCase):
    """מנוי מזוהה מהתנהגות, בלי רשימת ספקים לתחזק."""

    def test_three_different_months_make_it_recurring(self):
        for month in (1, 2, 3):
            expense(date(2026, month, 10), "90", merchant="שירות ענן")

        found = reporting.recurring_charges(date(2026, 1, 1), date(2026, 3, 31))

        self.assertEqual([r.merchant for r in found], ["שירות ענן"])
        self.assertEqual(found[0].yearly, Decimal("1080.00"))

    def test_two_months_are_not_enough(self):
        for month in (1, 2):
            expense(date(2026, month, 10), "90", merchant="שירות ענן")

        self.assertEqual(
            reporting.recurring_charges(date(2026, 1, 1), date(2026, 3, 31)), [],
        )

    def test_three_charges_in_one_month_are_not_a_subscription(self):
        """שלוש קניות באותו חודש אינן מנוי. מה שסופרים זה חודשים."""
        for day in (3, 10, 20):
            expense(date(2026, 1, day), "90", merchant="חנות")

        self.assertEqual(
            reporting.recurring_charges(date(2026, 1, 1), date(2026, 3, 31)), [],
        )

    def test_one_odd_charge_does_not_distort_the_typical_amount(self):
        """הסכום האופייני הוא החציון, ולכן חיוב חריג אחד אינו מזיז אותו."""
        for month in (1, 2, 3):
            expense(date(2026, month, 10), "90", merchant="שירות ענן")
        expense(date(2026, 4, 10), "9000", merchant="שירות ענן")

        found = reporting.recurring_charges(date(2026, 1, 1), date(2026, 4, 30))

        self.assertEqual(found[0].typical, Decimal("90.00"))


class AnomalyTests(TestCase):
    """סימון, לא חסימה."""

    def setUp(self):
        self.fuel = Category.objects.get(name="דלק")

    def test_a_category_that_jumped_is_flagged(self):
        for month in (1, 2, 3):
            expense(date(2026, month, 10), "100", self.fuel)
        expense(date(2026, 4, 10), "900", self.fuel)

        found = reporting.anomalies(date(2026, 4, 1), date(2026, 4, 30))

        self.assertTrue(any(a.kind == "category" for a in found))

    def test_a_steady_category_is_not_flagged(self):
        for month in (1, 2, 3, 4):
            expense(date(2026, month, 10), "100", self.fuel)

        found = reporting.anomalies(date(2026, 4, 1), date(2026, 4, 30))

        self.assertFalse(any(a.kind == "category" for a in found))

    def test_a_brand_new_merchant_is_flagged(self):
        expense(date(2026, 1, 10), "100", self.fuel, merchant="ספק ותיק")
        expense(date(2026, 4, 10), "100", self.fuel, merchant="ספק חדש")

        found = reporting.anomalies(date(2026, 4, 1), date(2026, 4, 30))

        self.assertTrue(
            any(a.kind == "merchant" and "ספק חדש" in a.headline for a in found)
        )

    def test_nothing_is_flagged_without_history(self):
        """חודש ראשון במערכת אינו חריג מכלום."""
        expense(date(2026, 4, 10), "5000", self.fuel, merchant="ספק")

        self.assertEqual(reporting.anomalies(date(2026, 4, 1), date(2026, 4, 30)), [])


class DashboardAccessTests(TestCase):
    """אותו שער כמו במסכי הניהול, גם כאן."""

    def setUp(self):
        self.outsider = User.objects.create_superuser(
            username="boss2", password="a-long-test-password",
        )
        self.owner = User.objects.create_user(
            username="finance2", password="a-long-test-password",
            is_staff=True, can_view_finance=True,
        )

    def test_a_stranger_is_sent_to_the_login_screen(self):
        answer = self.client.get("/finance/")

        self.assertEqual(answer.status_code, 302)
        self.assertIn("/admin/login/", answer["Location"])

    def test_a_superuser_without_the_flag_is_refused(self):
        self.client.force_login(self.outsider)

        for url in ["/finance/", "/finance/unclassified/", "/finance/pdf/"]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_the_area_owner_opens_the_dashboard(self):
        self.client.force_login(self.owner)

        self.assertEqual(self.client.get("/finance/").status_code, 200)


class DashboardPageTests(TestCase):
    """מה שמופיע על המסך."""

    def setUp(self):
        self.owner = User.objects.create_user(
            username="finance3", password="a-long-test-password",
            is_staff=True, can_view_finance=True,
        )
        self.client.force_login(self.owner)
        self.fuel = Category.objects.get(name="דלק")

    def test_the_numbers_carry_a_thousands_separator(self):
        """דוח כספי בלי מפריד אלפים קשה לקריאה."""
        income(date(2026, 5, 2), "248500")

        page = self.client.get("/finance/?from=2026-05-01&to=2026-05-31")

        self.assertContains(page, "248,500")

    def test_rows_waiting_for_approval_are_announced(self):
        """
        שורה שלא אושרה אינה בדוח, ולכן חייבים לומר שהיא קיימת -
        אחרת המספר ייראה נמוך בלי סיבה נראית לעין.
        """
        expense(date(2026, 5, 2), "500", self.fuel, is_confirmed=False)

        page = self.client.get("/finance/?from=2026-05-01&to=2026-05-31")

        self.assertContains(page, "ממתינות לאישור")

    def test_a_loss_is_shown_without_a_minus_sign_in_the_summary(self):
        """
        בכרטיס הסיכום ובשורה התחתונה המילה «הפסד» כבר אומרת את
        הכיוון, ולכן הסכום מוצג בלעדיו.

        בגרף המצטבר הסימן כן נשאר: קו שיורד מתחת לאפס הוא בדיוק מה
        שצריך לראות שם.
        """
        expense(date(2026, 5, 2), "8699", self.fuel)

        page = self.client.get("/finance/?from=2026-05-01&to=2026-05-31")
        body = page.content.decode()
        summary = body.split('class="fin-grid')[0]

        self.assertIn("הפסד", summary)
        self.assertIn("8,699", summary)
        self.assertNotIn("-8,699", summary)

    def test_a_broken_date_in_the_address_falls_back_instead_of_failing(self):
        """כתובת שהועתקה חלקית לא תפיל את הדוח."""
        self.assertEqual(self.client.get("/finance/?from=nonsense").status_code, 200)


class DrillDownTests(TestCase):
    """הקלוזאפ: מה בדיוק היה בקטגוריה."""

    def setUp(self):
        self.owner = User.objects.create_user(
            username="finance4", password="a-long-test-password",
            is_staff=True, can_view_finance=True,
        )
        self.client.force_login(self.owner)
        self.car = Category.objects.get(name="רכב", parent__isnull=True)
        self.fuel = Category.objects.get(name="דלק")
        self.salary = Category.objects.get(name="שכר מדריכים")

    def test_it_shows_the_rows_of_that_category_and_its_children(self):
        expense(date(2026, 5, 2), "300", self.fuel, description="תדלוק")
        expense(date(2026, 5, 3), "900", self.salary, description="משכורת")

        page = self.client.get(
            f"/finance/category/{self.car.pk}/?from=2026-05-01&to=2026-05-31"
        )

        self.assertContains(page, "תדלוק")
        self.assertNotContains(page, "משכורת")

    def test_it_respects_the_period(self):
        expense(date(2026, 4, 2), "300", self.fuel, description="חודש קודם")

        page = self.client.get(
            f"/finance/category/{self.car.pk}/?from=2026-05-01&to=2026-05-31"
        )

        self.assertNotContains(page, "חודש קודם")

    def test_a_subcategory_opens_on_its_own(self):
        """
        קודם לכן נפתחה קטגוריית אב בלבד, ולחיצה על «דלק» החזירה 404.
        הפילוח הוא הסיבה שבגללה יש תת-קטגוריות, ולכן הוא נפתח.
        """
        answer = self.client.get(
            f"/finance/category/{self.fuel.pk}/?from=2026-05-01&to=2026-05-31"
        )

        self.assertEqual(answer.status_code, 200)

    def test_a_subcategory_shows_only_its_own_rows(self):
        """אחרת לחיצה על «דלק» הייתה מחזירה את כל הרכב, והפילוח מיותר."""
        expense(date(2026, 5, 3), "500", self.fuel, description="תחנת דלק")
        expense(date(2026, 5, 4), "900", self.car, description="ביטוח חובה")

        page = self.client.get(
            f"/finance/category/{self.fuel.pk}/?from=2026-05-01&to=2026-05-31"
        )

        self.assertContains(page, "תחנת דלק")
        self.assertNotContains(page, "ביטוח חובה")

    def test_the_unclassified_screen_lists_what_has_no_category(self):
        expense(date(2026, 5, 2), "300", None, description="משהו")

        page = self.client.get("/finance/unclassified/?from=2026-05-01&to=2026-05-31")

        self.assertContains(page, "משהו")


class ExchangeRateServiceTests(TestCase):
    """שערי בנק ישראל, כולל מה שקורה כשהשירות אינו עונה."""

    PAYLOAD = {
        "exchangeRates": [
            {"key": "USD", "currentExchangeRate": 3.62, "unit": 1,
             "lastUpdate": "2026-05-14T00:00:00"},
            {"key": "EUR", "currentExchangeRate": 3.94, "unit": 1,
             "lastUpdate": "2026-05-14T00:00:00"},
            {"key": "JPY", "currentExchangeRate": 2.40, "unit": 100,
             "lastUpdate": "2026-05-14T00:00:00"},
        ]
    }

    def test_only_the_currencies_in_use_are_kept(self):
        found = rates_module._parse(self.PAYLOAD)

        self.assertEqual(set(found), {"USD", "EUR"})

    def test_the_rate_is_divided_by_the_unit(self):
        """שער מצוטט לפעמים למאה יחידות, ואז הוא גדול פי מאה."""
        payload = {"exchangeRates": [
            {"key": "USD", "currentExchangeRate": 362.0, "unit": 100,
             "lastUpdate": "2026-05-14T00:00:00"},
        ]}

        self.assertEqual(rates_module._parse(payload)["USD"][0], Decimal("3.6200"))

    def test_an_unknown_shape_is_refused_rather_than_guessed(self):
        with self.assertRaises(rates_module.RatesUnavailable):
            rates_module._parse({"something": "else"})

    def test_storing_is_repeatable(self):
        rates_module.store(rates_module._parse(self.PAYLOAD))
        rates_module.store(rates_module._parse(self.PAYLOAD))

        self.assertEqual(ExchangeRate.objects.count(), 2)

    def test_a_network_failure_leaves_the_last_known_rate(self):
        """
        הדשבורד אינו נשבר כששירות חיצוני למטה. הוא מציג את השער
        האחרון ואומר מאיזה תאריך הוא.
        """
        ExchangeRate.objects.create(
            currency="USD", rate_date=date(2026, 1, 1), rate=Decimal("3.5"),
        )

        def explode():
            raise rates_module.RatesUnavailable("אין רשת")

        original = rates_module.fetch
        rates_module.fetch = explode
        try:
            known = rates_module.refresh_if_stale()
        finally:
            rates_module.fetch = original

        self.assertEqual(len(known), 1)
        self.assertEqual(known[0].rate, Decimal("3.5"))


class DashboardPrintTests(TestCase):
    """הדשבורד כקובץ, לישיבה או לתיק."""

    def setUp(self):
        self.owner = User.objects.create_user(
            username="finance5", password="a-long-test-password",
            is_staff=True, can_view_finance=True,
        )
        self.client.force_login(self.owner)

    def test_it_returns_a_pdf_with_a_telling_name(self):
        income(date(2026, 5, 2), "1000")

        answer = self.client.get("/finance/pdf/?from=2026-05-01&to=2026-05-31")

        self.assertEqual(answer["Content-Type"], "application/pdf")
        self.assertTrue(answer.content.startswith(b"%PDF"))
        self.assertIn("2026-05-01", answer["Content-Disposition"])

    def _printed_page(self) -> str:
        """הדף כפי שמנוע ההדפסה מקבל אותו."""
        from django.template.loader import render_to_string

        from apps.core.pdf import embedded_font_css
        from apps.finance import views as finance_views

        period = {"start": date(2026, 5, 1), "end": date(2026, 5, 31),
                  "preset": "", "custom": True}
        request = self.client.request().wsgi_request
        request.user = self.owner
        context = finance_views._dashboard_context(request, period)
        context.update(
            printing=True, rates=[],
            stylesheet=finance_views._stylesheet(),
            print_css=finance_views._stylesheet("finance/dashboard_print.css"),
            font_css=embedded_font_css(),
        )
        return render_to_string("finance/dashboard_print.html", context)

    def test_the_printed_page_carries_its_own_styling(self):
        """
        מנוע ההדפסה טוען את הדף ממחרוזת ואינו פותר כתובות יחסיות,
        ולכן גיליון העיצוב חייב להיות בתוך הדף עצמו. בלי זה יוצא
        PDF לבן.

        הלוגו אינו נבדק כאן: הוא מגיע מנייר המכתבים וחוזר בכל עמוד,
        ולכן הוא אינו בגוף הדף.
        """
        page = self._printed_page()

        self.assertIn(".fin-kpi", page)
        self.assertIn("@page", page)

    def test_the_font_travels_inside_the_document(self):
        """
        גופן שנמשך מגוגל נפל בשרת, והמסמך כולו יצא בגופן ברירת
        המחדל בלי שדבר ייראה שבור בקוד. בהדפסה הוא מוטמע.
        """
        page = self._printed_page()

        self.assertIn("@font-face", page)
        self.assertIn("data:font/woff2;base64,", page)
        # הטווח של האותיות העבריות. בלעדיו העברית נבנית מהקובץ הלועזי.
        self.assertIn("U+0590-05FF", page)

    def test_the_stylesheets_are_not_html_escaped(self):
        """
        ג'אנגו מבריח גרשיים כברירת מחדל, וכך ‎@font-face‎ הגדיר גופן
        בשם ‎&#x27;Assistant&#x27;‎ שאינו קיים - והמסמך יצא בגופן
        אחר. התקלה אינה נראית בקוד, ולכן היא נבדקת כאן.
        """
        page = self._printed_page()

        self.assertIn("font-family:'Assistant'", page)
        self.assertNotIn("&#x27;Assistant&#x27;", page)
        # הבורר ‎.fin-card > h2‎ נשבר באותה הברחה
        self.assertNotIn("&gt; h2", page)

    def test_a_long_table_keeps_its_headings_on_every_page(self):
        """
        בלי הכלל הזה טבלת הרווח וההפסד נחתכה באמצע שורה, והעמוד
        שאחריה התחיל בלי כותרות.
        """
        page = self._printed_page()

        self.assertIn("display: table-header-group", page)
        self.assertIn("break-inside: avoid", page)

    def test_no_template_comment_leaks_onto_the_page(self):
        """
        ‎{# ... #}‎ על פני כמה שורות אינו הערה בג'נגו אלא טקסט רגיל,
        והוא נדפס. הבדיקה תופסת את זה במקום שהדף ייצא ללקוח עם
        הערה פנימית בראשו.
        """
        from pathlib import Path

        for name in ["base.html", "dashboard.html", "category.html",
                     "dashboard_print.html"]:
            with self.subTest(template=name):
                text = Path("templates/finance", name).read_text(encoding="utf-8")
                for line in text.splitlines():
                    if "{#" in line:
                        self.assertIn("#}", line, f"הערה שנפתחה ולא נסגרה: {line}")


class WhyTheReadingFailedTests(IngestFixture):
    """
    הכישלון צריך לומר מה לעשות.

    «הקריאה נכשלה» בלי סיבה שולח את מי שהעלה לנחש. כל אחד מהמקרים
    כאן נתקל במשתמש אמיתי, ולכל אחד יש פעולה אחרת לגמרי.
    """

    def raw(self, payload: bytes, kind=SourceKind.BANK):
        upload = SimpleUploadedFile("probe.xlsx", payload)
        return self.source(kind, upload)

    def test_a_pdf_is_named_as_a_pdf(self):
        with self.assertRaises(IngestError) as caught:
            ingest(self.raw(b"%PDF-1.7\nnot a spreadsheet"))
        self.assertIn("PDF", str(caught.exception))

    def test_the_old_excel_format_says_how_to_convert_it(self):
        payload = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 40
        with self.assertRaises(IngestError) as caught:
            ingest(self.raw(payload))
        self.assertIn("xlsx", str(caught.exception))

    def test_a_file_that_is_not_a_spreadsheet_at_all(self):
        with self.assertRaises(IngestError) as caught:
            ingest(self.raw("סתם טקסט".encode("utf-8")))
        self.assertIn("אינו גיליון אקסל", str(caught.exception))

    def test_a_vanished_file_explains_that_uploads_do_not_survive_a_deploy(self):
        """
        הדיסק של השרת נבנה מחדש בכל עדכון גרסה, והקובץ נעלם איתו.
        זה המקרה שאירע בפועל, ובלי ההסבר הוא נראה כתקלה במערכת.
        """
        from pathlib import Path

        source = self.source(SourceKind.BANK, self.bank_file([
            ["10/02/2026", 55, "תחנת דלק", "", "ref-1", "", 300, "", 9700, ""],
        ]))
        Path(source.upload.path).unlink()

        with self.assertRaises(IngestError) as caught:
            ingest(source)
        message = str(caught.exception)
        self.assertIn("אינו נמצא בשרת", message)
        self.assertIn("להעלות אותו מחדש", message)

    def test_the_wrong_kind_points_at_the_field_to_change(self):
        """קובץ כרטיס שסומן כעובר ושב: שינוי שדה אחד, לא קובץ אחר."""
        source = self.source(SourceKind.BANK, self.card_file([
            ["01/05/2026", "ספק כלשהו", 120, 120, "רגילה", "שירותים", ""],
        ]))
        with self.assertRaises(IngestError) as caught:
            ingest(source)
        self.assertIn("סוג הקובץ", str(caught.exception))

    def test_an_unreadable_bank_file_still_says_which_columns_are_missing(self):
        """כשהקובץ אינו דומה לאף אחד מהשניים, ההודעה המקורית נשמרת."""
        source = self.source(SourceKind.BANK, SimpleUploadedFile(
            "odd.xlsx", workbook_bytes(0, ["עמודה א", "עמודה ב"], [[1, 2]]),
        ))
        with self.assertRaises(IngestError) as caught:
            ingest(source)
        self.assertIn("שורת כותרות", str(caught.exception))


class LearningTheClassificationTests(TestCase):
    """
    הקטגוריות קיימות, אבל אף שורה אינה מסווגת מאליה.

    הפער הזה הוא שהשאיר את דוח הרווח וההפסד כשורה אחת. הבדיקות כאן
    מוודאות שאמירה אחת מספיקה, ושהיא אינה נדרשת שוב בחודש הבא.
    """

    def setUp(self):
        self.fuel = Category.objects.get(name="דלק")
        self.salaries = Category.objects.get(name="שכר מדריכים")

    def row(self, merchant, description="", category=None):
        return Transaction.objects.create(
            occurred_on=date(2026, 5, 4),
            description=description or merchant,
            merchant=merchant,
            direction=Direction.EXPENSE,
            amount=Decimal("120.00"),
            amount_ils=Decimal("120.00"),
            category=category,
            is_confirmed=True,
        )

    def test_the_number_in_a_station_name_does_not_block_the_next_match(self):
        """«פז 12345» ו«פז 67890» הם אותה תחנה מבחינת הדוח."""
        self.assertEqual(classify.pattern_for(self.row("פז 12345")), "פז")

    def test_one_decision_classifies_next_months_file(self):
        classify.learn(self.row("תחנת דלק פז"), self.fuel)

        fresh = self.row("תחנת דלק פז 8891")
        self.assertEqual(classify.apply_rules(Transaction.objects.filter(pk=fresh.pk)), 1)
        fresh.refresh_from_db()
        self.assertEqual(fresh.category, self.fuel)

    def test_a_correction_updates_the_rule_instead_of_duplicating_it(self):
        row = self.row("ספק כלשהו")
        classify.learn(row, self.fuel)
        classify.learn(row, self.salaries)

        rules = ClassificationRule.objects.filter(pattern="ספק כלשהו")
        self.assertEqual(rules.count(), 1)
        self.assertEqual(rules.first().category, self.salaries)

    def test_the_longest_rule_wins(self):
        """«תחנת דלק פז» גובר על «פז», ולא לפי סדר מקרי."""
        ClassificationRule.objects.create(pattern="פז", category=self.salaries)
        ClassificationRule.objects.create(pattern="תחנת דלק פז", category=self.fuel)

        row = self.row("תחנת דלק פז")
        classify.apply_rules(Transaction.objects.filter(pk=row.pk))
        row.refresh_from_db()
        self.assertEqual(row.category, self.fuel)

    def test_a_hand_made_classification_is_never_overwritten(self):
        """סיווג שנקבע בידי אדם הוא החלטה, לא ניחוש."""
        ClassificationRule.objects.create(pattern="ספק", category=self.fuel)
        row = self.row("ספק כלשהו", category=self.salaries)

        self.assertEqual(classify.apply_rules(Transaction.objects.filter(pk=row.pk)), 0)
        row.refresh_from_db()
        self.assertEqual(row.category, self.salaries)

    def test_a_pattern_too_short_to_be_safe_is_not_learned(self):
        """«רכב» היה בולע «רכבת»."""
        self.assertIsNone(classify.learn(self.row("או"), self.fuel))

    def test_the_report_splits_once_the_rows_are_classified(self):
        """השאלה שנשאלה: למה הדוח אינו מפורק. התשובה: הסיווג."""
        self.row("תחנת דלק")
        self.row("משכורת מדריך")

        before = reporting.profit_and_loss(date(2026, 5, 1), date(2026, 5, 31))
        self.assertEqual(len(before["expense_lines"]), 1)

        Transaction.objects.filter(merchant="תחנת דלק").update(category=self.fuel)
        Transaction.objects.filter(merchant="משכורת מדריך").update(category=self.salaries)

        after = reporting.profit_and_loss(date(2026, 5, 1), date(2026, 5, 31))
        self.assertEqual(
            {line.name for line in after["expense_lines"]}, {"רכב", "מדריכים"},
        )


class ClassifyScreenTests(TestCase):
    """מסך הסיווג ההמוני, מקצה לקצה."""

    LIST = "/admin/finance/transaction/"

    def setUp(self):
        self.owner = User.objects.create_user(
            username="finance-classify", password="a-long-test-password",
            is_staff=True, is_superuser=True, can_view_finance=True,
        )
        self.client.force_login(self.owner)
        self.fuel = Category.objects.get(name="דלק")
        self.rows = [
            Transaction.objects.create(
                occurred_on=date(2026, 5, day),
                description="תחנת דלק", merchant="תחנת דלק",
                direction=Direction.EXPENSE,
                amount=Decimal("200.00"), amount_ils=Decimal("200.00"),
                is_confirmed=True,
            )
            for day in (3, 4)
        ]

    def post(self, data):
        return self.client.post(self.LIST, {
            "action": "classify_rows",
            "_selected_action": [str(row.pk) for row in self.rows],
            **data,
        }, follow=True)

    def test_the_first_step_asks_which_category(self):
        page = self.post({})

        self.assertEqual(page.status_code, 200)
        body = page.content.decode()
        self.assertIn("לאיזו קטגוריה", body)
        self.assertIn("לזכור את זה לפעם הבאה", body)
        # הרגע שבו מגלים שחסרה קטגוריה הוא הרגע שבו בוחרים אחת
        self.assertIn("חסרה קטגוריה?", body)
        self.assertIn("/admin/finance/category/", body)

    def test_applying_classifies_every_selected_row(self):
        self.post({"apply": "1", "category": str(self.fuel.pk), "remember": "1"})

        for row in self.rows:
            row.refresh_from_db()
            self.assertEqual(row.category, self.fuel)

    def test_remembering_creates_a_rule_that_catches_the_next_file(self):
        self.post({"apply": "1", "category": str(self.fuel.pk), "remember": "1"})

        self.assertTrue(
            ClassificationRule.objects.filter(
                pattern="תחנת דלק", category=self.fuel,
            ).exists()
        )

    def test_without_the_tick_nothing_is_remembered(self):
        self.post({"apply": "1", "category": str(self.fuel.pk)})

        self.assertFalse(ClassificationRule.objects.exists())
        self.rows[0].refresh_from_db()
        self.assertEqual(self.rows[0].category, self.fuel)

    def test_an_empty_category_is_refused_rather_than_guessed(self):
        self.post({"apply": "1", "category": ""})

        self.rows[0].refresh_from_db()
        self.assertIsNone(self.rows[0].category)

    def test_someone_without_the_flag_cannot_reach_the_screen(self):
        self.client.force_login(User.objects.create_user(
            username="no-finance-classify", password="a-long-test-password",
            is_staff=True, is_superuser=True,
        ))
        self.assertEqual(self.client.get(self.LIST).status_code, 403)


class InvoiceIntoTheReportTests(TestCase):
    """
    החשבונית היא מקור ההכנסה. הבדיקות כאן שומרות על שני דברים:
    שההכנסה אכן מגיעה לדוח, ושהיא אינה מגיעה אליו פעמיים.
    """

    def invoice(self, **extra):
        values = dict(
            number="2026-001", client_name="לקוח לדוגמה",
            issued_on=date(2026, 5, 1),
            amount_before_vat=Decimal("10000.00"),
            vat_amount=Decimal("1800.00"),
            amount_total=Decimal("11800.00"),
        )
        values.update(extra)
        return Invoice.objects.create(**values)

    def bank_income(self, amount, when):
        source = SourceFile.objects.create(kind=SourceKind.BANK)
        return Transaction.objects.create(
            source_file=source, source_row=2, occurred_on=when,
            description="העברה מלקוח", merchant="העברה מלקוח",
            direction=Direction.INCOME, amount=amount, amount_ils=amount,
            is_confirmed=True,
        )

    def test_an_invoice_counts_from_the_moment_it_is_saved(self):
        """אין שלב ביניים: חשבונית שנשמרה היא הכנסה."""
        invoice = self.invoice()
        transaction = invoice.sync_transaction()

        self.assertIsNotNone(transaction)
        self.assertEqual(transaction.direction, Direction.INCOME)
        self.assertEqual(transaction.amount_ils, Decimal("11800.00"))
        self.assertTrue(transaction.is_confirmed)

    def test_the_income_is_dated_by_the_issue_date(self):
        """חשבונית שהופקה במאי היא הכנסה של מאי."""
        invoice = self.invoice(issued_on=date(2026, 5, 1))
        transaction = invoice.sync_transaction()

        self.assertEqual(transaction.occurred_on, date(2026, 5, 1))
        totals = reporting.totals(date(2026, 5, 1), date(2026, 5, 31))
        self.assertEqual(totals.income, Decimal("11800.00"))

    def test_the_payment_date_is_taken_from_the_issue_date(self):
        """לא מבקשים תאריך שני, ולא מחכים לסימון ידני."""
        invoice = self.invoice(issued_on=date(2026, 6, 3))

        self.assertTrue(invoice.is_paid)
        self.assertEqual(invoice.paid_on, date(2026, 6, 3))

    def test_a_payment_date_that_was_typed_in_is_overridden(self):
        """ההגדרה אחת: תאריך ההפקה. גם אם הוזן אחר."""
        invoice = self.invoice(
            issued_on=date(2026, 5, 1), paid_on=date(2026, 7, 9),
        )
        self.assertEqual(invoice.paid_on, date(2026, 5, 1))

    def test_the_income_lands_under_the_income_category(self):
        invoice = self.invoice(issued_on=date(2026, 5, 20))
        self.assertEqual(invoice.sync_transaction().category.name, "הדרכות")

    def test_correcting_the_amount_fixes_the_row_instead_of_adding_one(self):
        invoice = self.invoice(issued_on=date(2026, 5, 20))
        invoice.sync_transaction()

        invoice.amount_total = Decimal("12000.00")
        invoice.save()
        invoice.sync_transaction()

        rows = Transaction.objects.filter(direction=Direction.INCOME)
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.first().amount_ils, Decimal("12000.00"))

    def test_an_invoice_always_carries_an_issue_date(self):
        """
        ולכן אין חשבונית שאינה נספרת.

        תאריך ההפקה הוא שדה חובה במסד, ושדות התשלום נגזרים ממנו
        בשמירה. אין מצב שבו חשבונית נשמרת ואינה מגיעה לדוח.
        """
        with self.assertRaises(IntegrityError):
            Invoice.objects.create(
                number="2026-900", client_name="לקוח לדוגמה",
                issued_on=None,
                amount_before_vat=Decimal("100.00"),
                vat_amount=Decimal("18.00"),
                amount_total=Decimal("118.00"),
            )

    def test_clearing_the_payment_fields_removes_the_row(self):
        """
        המנגנון שמוציא חשבונית מהדוח נשאר שלם.

        הוא אינו נגיש מהמסך עוד, אבל הוא מה ששומר שלא תישאר תנועה
        יתומה אם ההגדרה תשתנה ויחזרו שני תאריכים.
        """
        invoice = self.invoice()
        invoice.sync_transaction()

        Invoice.objects.filter(pk=invoice.pk).update(
            is_paid=False, paid_on=None,
        )
        invoice.refresh_from_db()
        invoice.sync_transaction()

        self.assertEqual(
            Transaction.objects.filter(direction=Direction.INCOME).count(), 0,
        )

    def test_the_same_payment_in_the_bank_file_is_excluded_once(self):
        """התשלום מופיע גם כזכות בדף הבנק. הוא נספר פעם אחת."""
        bank = self.bank_income(Decimal("11800.00"), date(2026, 5, 22))
        invoice = self.invoice(issued_on=date(2026, 5, 20))
        invoice.sync_transaction()

        self.assertEqual(invoice.exclude_the_matching_bank_row(), bank)
        bank.refresh_from_db()
        self.assertTrue(bank.is_excluded)
        self.assertIn("2026-001", bank.excluded_reason)

        totals = reporting.totals(date(2026, 5, 1), date(2026, 5, 31))
        self.assertEqual(totals.income, Decimal("11800.00"))

    def test_a_payment_far_from_the_invoice_date_is_left_alone(self):
        far = self.bank_income(Decimal("11800.00"), date(2026, 8, 1))
        invoice = self.invoice(issued_on=date(2026, 5, 20))
        invoice.sync_transaction()

        self.assertIsNone(invoice.exclude_the_matching_bank_row())
        far.refresh_from_db()
        self.assertFalse(far.is_excluded)

    def test_only_the_closest_of_two_similar_payments_is_excluded(self):
        """שני תשלומים זהים באותו שבוע הם מקרה אמיתי, לא כפילות."""
        near = self.bank_income(Decimal("11800.00"), date(2026, 5, 21))
        also = self.bank_income(Decimal("11800.00"), date(2026, 5, 27))
        invoice = self.invoice(issued_on=date(2026, 5, 20))
        invoice.sync_transaction()
        invoice.exclude_the_matching_bank_row()

        near.refresh_from_db()
        also.refresh_from_db()
        self.assertTrue(near.is_excluded)
        self.assertFalse(also.is_excluded)


class TheUploadScreenOffersOnlyWhatItCanReadTests(TestCase):
    """«חשבונית» הופיעה ברשימה, ושום דבר לא קרא אותה."""

    def setUp(self):
        self.client.force_login(User.objects.create_user(
            username="finance-upload", password="a-long-test-password",
            is_staff=True, is_superuser=True, can_view_finance=True,
        ))

    def test_adding_a_file_offers_bank_and_card_only(self):
        page = self.client.get("/admin/finance/sourcefile/add/")
        choices = dict(page.context["adminform"].form.fields["kind"].choices)

        self.assertIn(SourceKind.BANK, choices)
        self.assertIn(SourceKind.CARD, choices)
        self.assertNotIn(SourceKind.INVOICE, choices)

    def test_the_screen_says_where_invoices_go(self):
        page = self.client.get("/admin/finance/sourcefile/add/")
        self.assertIn("חשבוניות", page.content.decode())

    def test_an_existing_invoice_row_still_opens(self):
        """ערך שכבר נשמר מוצג כפי שהוא, ואינו הופך לשגיאה."""
        source = SourceFile.objects.create(kind=SourceKind.INVOICE)
        page = self.client.get(f"/admin/finance/sourcefile/{source.pk}/change/")

        self.assertEqual(page.status_code, 200)
        choices = dict(page.context["adminform"].form.fields["kind"].choices)
        self.assertIn(SourceKind.INVOICE, choices)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="kollis-invoice-media-"))
class InvoiceScreenTests(TestCase):
    """המסלול שעידן יעבור: לצרף PDF, למלא ארבעה שדות, לשמור."""

    def setUp(self):
        self.client.force_login(User.objects.create_user(
            username="finance-invoice", password="a-long-test-password",
            is_staff=True, is_superuser=True, can_view_finance=True,
        ))

    def form(self, **extra):
        values = {
            "number": "2026-014", "client_name": "לקוח לדוגמה",
            "issued_on": "2026-05-01", "due_on": "",
            "amount_before_vat": "10000.00", "vat_amount": "1800.00",
            "amount_total": "11800.00", "currency": "ILS",
            "is_paid": "on", "paid_on": "2026-05-20", "notes": "",
            "document": SimpleUploadedFile(
                "invoice.pdf", b"%PDF-1.7 fake", content_type="application/pdf",
            ),
        }
        values.update(extra)
        return values

    def test_saving_a_paid_invoice_puts_it_in_the_report(self):
        page = self.client.post(
            "/admin/finance/invoice/add/", self.form(), follow=True,
        )
        self.assertEqual(page.status_code, 200)

        invoice = Invoice.objects.get(number="2026-014")
        self.assertIsNotNone(invoice.transaction)
        self.assertEqual(invoice.transaction.direction, Direction.INCOME)
        self.assertIn("נכנסה לדוח", page.content.decode())

    def test_the_pdf_itself_is_kept(self):
        self.client.post("/admin/finance/invoice/add/", self.form(), follow=True)

        invoice = Invoice.objects.get(number="2026-014")
        self.assertTrue(invoice.document.name.endswith(".pdf"))
        self.assertTrue(Path(invoice.document.path).exists())

    def test_attaching_the_pdf_is_enough(self):
        """
        השאלה שנשאלה: למה צריך להקליד את מה שכבר כתוב בחשבונית.

        לא צריך. מצרפים ושומרים, והשדות נקראים מהקובץ עצמו.
        """
        from apps.core.pdf import html_to_pdf

        page = self.client.post("/admin/finance/invoice/add/", {
            "number": "", "client_name": "", "issued_on": "", "due_on": "",
            "amount_before_vat": "", "vat_amount": "", "amount_total": "",
            "currency": "ILS", "is_paid": "", "paid_on": "", "notes": "",
            "document": SimpleUploadedFile(
                "invoice.pdf", html_to_pdf(INVOICE_HTML),
                content_type="application/pdf",
            ),
        }, follow=True)

        invoice = Invoice.objects.get()
        self.assertEqual(invoice.number, "274")
        self.assertEqual(invoice.client_name, "Example Training Partners")
        self.assertEqual(invoice.issued_on, date(2026, 5, 3))
        self.assertEqual(invoice.amount_total, Decimal("4720.00"))
        self.assertIn("נקרא מהקובץ", page.content.decode())

    def test_a_file_it_cannot_read_says_exactly_what_to_type(self):
        """
        חשבונית סרוקה אינה ניתנת לקריאה, וזה צריך להיאמר במילים.

        שבע שגיאות שדה נפרדות לא היו מסבירות למה הן שם.
        """
        page = self.client.post("/admin/finance/invoice/add/", {
            "number": "", "client_name": "", "issued_on": "", "due_on": "",
            "amount_before_vat": "", "vat_amount": "", "amount_total": "",
            "currency": "ILS", "is_paid": "", "paid_on": "", "notes": "",
            "document": SimpleUploadedFile(
                "scan.pdf", b"%PDF-1.7 not really", content_type="application/pdf",
            ),
        })

        self.assertFalse(Invoice.objects.exists())
        body = page.content.decode()
        self.assertIn("יש למלא ידנית", body)
        self.assertIn("מספר חשבונית", body)

    def test_an_invoice_enters_the_report_the_moment_it_is_saved(self):
        """בלי סימון «שולמה» ובלי תאריך שני."""
        page = self.client.post("/admin/finance/invoice/add/", self.form(
            is_paid="", paid_on="",
        ), follow=True)

        invoice = Invoice.objects.get(number="2026-014")
        self.assertIsNotNone(invoice.transaction)
        self.assertEqual(invoice.transaction.occurred_on, invoice.issued_on)
        self.assertIn("נכנסה לדוח כהכנסה", page.content.decode())

    def tearDown(self):
        for invoice in Invoice.all_objects.all():
            if invoice.document:
                invoice.document.delete(save=False)


class StarterRulesTests(TestCase):
    """
    מאגר הפתיחה, כדי שהחודש הראשון לא יהיה כולו ידני.

    שתי סכנות נבדקות כאן: כלל שאינו תופס את מה שהוא אמור, וכלל
    שתופס יותר מדי. השנייה גרועה יותר, כי היא מסווגת בשקט.
    """

    def setUp(self):
        call_command("seed_classification_rules", verbosity=0)

    def row(self, merchant):
        return Transaction.objects.create(
            occurred_on=date(2026, 5, 4), description=merchant, merchant=merchant,
            direction=Direction.EXPENSE,
            amount=Decimal("100"), amount_ils=Decimal("100"), is_confirmed=True,
        )

    def classified_as(self, merchant) -> str | None:
        row = self.row(merchant)
        classify.apply_rules(Transaction.objects.filter(pk=row.pk))
        row.refresh_from_db()
        return row.category.name if row.category else None

    def test_the_obvious_merchants_land_where_they_should(self):
        for merchant, expected in [
            ("תחנת דלק פז 1180", "דלק"),
            ("סונול ישראל", "דלק"),
            ("הראל חברה לביטוח", "ביטוחי חברה"),
            ("MICROSOFT*OFFICE 365", "מנויים ותוכנה"),
            ("ANTHROPIC CLAUDE", "מנויים ותוכנה"),
            ("פרטנר תקשורת", "תקשורת"),
            ("אל על נתיבי אויר", "כרטיסי טיסה"),
            ("BOOKING.COM", "לינה ואש\"ל בחו\"ל"),
            ("פנגו חניה", "אגרות, כבישי אגרה וחניה"),
        ]:
            with self.subTest(merchant=merchant):
                self.assertEqual(self.classified_as(merchant), expected)

    def test_a_short_pattern_does_not_swallow_a_longer_word(self):
        """«פז» אינו «נפזר», ו«טן» אינו «קיטן». זו הסכנה האמיתית."""
        for merchant in ["נפזר בשטח", "קיטן הקיץ", "דלקת גרון מרפאה"]:
            with self.subTest(merchant=merchant):
                self.assertIsNone(self.classified_as(merchant))

    def test_nothing_ambiguous_was_seeded(self):
        """בנקים והעברות תלויים בהקשר, וכלל שמנחש אותם מסווג בשקט."""
        for merchant in ["העברה בנקאית", "משיכת מזומן", "בנק הפועלים",
                         "העברה מלקוח", "הפקדה"]:
            with self.subTest(merchant=merchant):
                self.assertIsNone(self.classified_as(merchant))

    def test_running_it_again_does_not_overwrite_a_correction(self):
        """תיקון שנעשה ביד לא נמחק בעליית גרסה."""
        rule = ClassificationRule.objects.get(pattern="פז")
        rule.category = Category.objects.get(name="שכר מדריכים")
        rule.save()

        call_command("seed_classification_rules", verbosity=0)
        rule.refresh_from_db()
        self.assertEqual(rule.category.name, "שכר מדריכים")


class TheFinanceMenuTests(TestCase):
    """
    שני מסכים בלבד: דשבורד וטעינת קבצים.

    תנועות, חשבוניות וקטגוריות ירדו מהתפריט אך נשארו נגישים. בדיקה
    שהם נגישים חשובה יותר מהבדיקה שהם מוסתרים: מסך שאי אפשר להגיע
    אליו הוא מסך שאבד.
    """

    def setUp(self):
        self.owner = User.objects.create_user(
            username="finance-menu", password="a-long-test-password",
            is_staff=True, is_superuser=True, can_view_finance=True,
        )
        self.client.force_login(self.owner)

    def finance_entries(self) -> list[str]:
        page = self.client.get("/admin/")
        section = next(
            s for s in page.context["app_list"] if s["name"] == "כספים"
        )
        return [model["name"] for model in section["models"]]

    def test_only_two_entries_are_listed(self):
        self.assertEqual(self.finance_entries(), ["דשבורד", "טעינת קבצים"])

    def test_the_hidden_screens_are_still_reachable(self):
        for path in ["/admin/finance/transaction/",
                     "/admin/finance/invoice/",
                     "/admin/finance/category/"]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_the_loading_screen_offers_the_three_things_one_can_load(self):
        body = self.client.get("/admin/finance/sourcefile/").content.decode()

        self.assertIn("?kind=bank", body)
        self.assertIn("?kind=card", body)
        self.assertIn("/admin/finance/invoice/add/", body)

    def test_a_button_decides_the_kind_so_it_cannot_be_mismarked(self):
        page = self.client.get("/admin/finance/sourcefile/add/?kind=card")
        self.assertEqual(
            page.context["adminform"].form.initial.get("kind"), "card",
        )

    def test_a_file_links_to_the_rows_that_came_from_it(self):
        source = SourceFile.objects.create(kind=SourceKind.BANK, rows_read=7)
        body = self.client.get("/admin/finance/sourcefile/").content.decode()

        self.assertIn(f"source_file__id__exact={source.pk}", body)
        self.assertIn("לצפייה ב-7 תנועות", body)


class SectorAndInstructorTests(IngestFixture):
    """
    שני מקורות ידע שאינם דורשים ללמד את המערכת דבר מראש.

    השאלה שנשאלה הייתה אם אפשר לסווג בלי לפנות לשירות חיצוני. אפשר,
    ומשני כיוונים: חברת האשראי כבר כתבה בקובץ מה הענף של כל חיוב,
    ורשימת המדריכים כבר יושבת במערכת. שניהם בתוך השרת, ושום שם ספק
    אינו יוצא לשום מקום.
    """

    def setUp(self):
        self.fuel = Category.objects.get(name="דלק")
        self.salaries = Category.objects.get(name="שכר מדריכים")

    def card_row(self, merchant, sector, amount="120.00"):
        return ["01/05/2026", merchant, amount, amount, "רגילה", sector, ""]

    def bank_row(self, detail, debit="900.00", credit=None):
        return ["04/05/2026", "20", "העברה", detail, "7731", "",
                debit, credit, "5000.00", ""]

    def read_card(self, rows):
        source = self.source(SourceKind.CARD, self.card_file(rows))
        return source, ingest(source)

    def read_bank(self, rows):
        source = self.source(SourceKind.BANK, self.bank_file(rows))
        return source, ingest(source)

    # -- הענף של חברת האשראי

    def test_the_sector_classifies_a_merchant_nobody_taught(self):
        """ספק שהמערכת לא ראתה מעולם, ובכל זאת מסווג."""
        _, result = self.read_card([self.card_row("ספק דלק אלמוני", "אנרגיה")])

        row = Transaction.objects.get()
        self.assertEqual(row.category, self.fuel)
        self.assertEqual(result.by_sector, 1)

    def test_meals_and_medical_have_a_home(self):
        """
        שני הענפים שהשאירו את רוב השורות ללא סיווג.

        הקליטה הראשונה מקובץ אמיתי הראתה שכל השורות שלא סווגו הגיעו
        מענפים שלא היה להם מקום בקטגוריות. אלה קיבלו בית.
        """
        _, result = self.read_card([
            self.card_row("בית קפה כלשהו", "מסעדות"),
            self.card_row("מרפאה כלשהי", "רפואה ובריאות"),
        ])

        found = {str(row.category) for row in Transaction.objects.all()}
        self.assertEqual(found, {'אש"ל וכיבוד / מסעדות ואירוח', "רפואה ובריאות"})
        self.assertEqual(result.by_sector, 2)

    def test_a_sector_with_no_matching_category_says_so(self):
        """
        «שונות» אינו אומר דבר, ולכן אין לו קטגוריה.

        קטגוריה בשם הזה הייתה רק מעבירה את חוסר הידיעה אל תוך הדוח.
        השורה נשארת ללא סיווג, וההודעה אומרת למה.
        """
        _, result = self.read_card([self.card_row("ספק כלשהו", "שונות")])

        self.assertIsNone(Transaction.objects.get().category)
        self.assertIn("שונות", result.summary)
        self.assertIn("אין להם קטגוריה מתאימה", result.summary)

    def test_the_abroad_rule_is_written_where_it_is_needed(self):
        """אש"ל בחו"ל נשאר תחת «טיסות», והכלל כתוב בקטגוריה עצמה."""
        meals = Category.objects.get(name='אש"ל וכיבוד', parent__isnull=True)
        self.assertIn("טיסות", meals.notes)

    def test_a_sector_that_was_never_seen_is_reported_as_well(self):
        """חברת אשראי אחרת משתמשת במילים אחרות, וזה צריך להיאמר."""
        _, result = self.read_card([self.card_row("ספק", "ענף שלא נראה כאן")])

        self.assertIn("ענף שלא נראה כאן", result.summary)

    def test_what_the_card_taught_classifies_the_bank_page(self):
        """
        הגשר שנשאל עליו: ידע שנוצר בכרטיס, ומוחל על העובר ושב.

        בדף העובר ושב אין עמודת ענף. בלי הלמידה הזו היה אותו ספק חוזר
        «ללא סיווג» בכל פעם שהוא משולם בהוראת קבע מהחשבון.
        """
        self.read_card([self.card_row("תחנת אלמוני", "אנרגיה")])

        _, result = self.read_bank([self.bank_row("תחנת אלמוני")])

        bank_row = Transaction.objects.get(source_file__kind=SourceKind.BANK)
        self.assertEqual(bank_row.category, self.fuel)
        self.assertEqual(result.by_rule, 1)

    def test_a_sector_never_overwrites_what_a_person_decided(self):
        """מסקנה מענף היא השערה סבירה, לא החלטה."""
        ClassificationRule.objects.create(pattern="ספק אלמוני", category=self.salaries)

        _, result = self.read_card([self.card_row("ספק אלמוני", "אנרגיה")])

        self.assertEqual(Transaction.objects.get().category, self.salaries)
        self.assertEqual(result.by_rule, 1)
        self.assertEqual(
            ClassificationRule.objects.get(pattern="ספק אלמוני").category,
            self.salaries,
        )

    # -- שם המדריך

    def instructor(self, full_name):
        from apps.training.models import Instructor

        return Instructor.objects.create(full_name=full_name)

    def test_a_payment_to_an_instructor_is_recognised_by_name(self):
        self.instructor("אורי אלמוני")

        _, result = self.read_bank([self.bank_row("אורי אלמוני")])

        row = Transaction.objects.get()
        self.assertEqual(row.category, self.salaries)
        self.assertEqual(result.by_instructor, 1)
        self.assertIn("אורי אלמוני", row.notes)

    def test_a_surname_on_its_own_is_not_enough(self):
        """שם משפחה לבדו מופיע גם אצל ספקים שאינם המדריך."""
        self.instructor("אורי אלמוני")

        self.read_bank([self.bank_row("אלמוני ובניו בעמ")])

        self.assertIsNone(Transaction.objects.get().category)

    def test_a_one_word_name_is_never_matched(self):
        """«דני» לבדו היה תופס כל שורה שבה מופיעה המילה."""
        self.instructor("דני")

        self.read_bank([self.bank_row("דני")])

        self.assertIsNone(Transaction.objects.get().category)

    def test_an_instructor_match_does_not_become_a_rule(self):
        """
        הבדיקה מול רשימת המדריכים חיה בכל הרצה.

        כלל היה נשאר גם אחרי שהמדריך יצא, ואז תשלום לספק בעל שם דומה
        היה מסווג כשכר.
        """
        self.instructor("אורי אלמוני")
        self.read_bank([self.bank_row("אורי אלמוני")])

        self.assertFalse(ClassificationRule.objects.exists())

    # -- הכיוון

    def test_a_refund_does_not_inherit_an_expense_category(self):
        """
        אותו ספק מופיע גם כהוצאה וגם כזיכוי.

        החזר מחברת ביטוח מגיע מאותו שם שממנו יצא התשלום. בלי הבדיקה
        הזו היה הזיכוי יורש קטגוריית הוצאה ומעוות את הדוח.
        """
        ClassificationRule.objects.create(pattern="מבטח אלמוני", category=self.fuel)

        self.read_bank([self.bank_row("מבטח אלמוני", debit=None, credit="400.00")])

        row = Transaction.objects.get()
        self.assertEqual(row.direction, Direction.INCOME)
        self.assertIsNone(row.category)


# ----------------------------------------------------- קריאת חשבונית

INVOICE_HTML = """
<!doctype html><html dir="rtl" lang="he"><meta charset="utf-8">
<body style="font-family:Arial">
  <p>הופק ב 03/05/2026 09:14 | חשבונית מס 274 | עמוד 1 מתוך 1</p>
  <p>לכבוד: 03/05/2026</p>
  <p>Example Training Partners</p>
  <p>ח.פ/ת.ז 512345678</p>
  <p>לתשלום עד 02/06/2026</p>
  <table>
    <tr><td>מק"ט</td><td>כמות</td><td>פירוט</td><td>מחיר</td><td>סה"כ</td></tr>
    <tr><td>1</td><td>1</td><td>יום הדרכה</td><td>&#8362;4,000.00</td>
        <td>&#8362;4,000.00</td></tr>
  </table>
  <p>סה"כ &#8362;4,000.00</p>
  <p>מע"מ 18% &#8362;720.00</p>
  <p>סה"כ לתשלום &#8362;4,720.00</p>
</body></html>
"""


class InvoiceReaderTests(TestCase):
    """
    קריאת הפרטים מתוך ה-PDF, במקום הקלדה.

    השאלה שנשאלה: למה צריך להקליד את מה שכבר כתוב בחשבונית. התשובה
    היא שלא צריך - אבל רק כל עוד הקריאה נשענת על המילים שהחשבונית
    כותבת, ולא על מיקום בעמוד שישתנה בחשבונית הבאה.

    הסכומים כאן מומצאים. חשבונית אמיתית נבדקה ביד, ואין ממנה דבר בקוד.
    """

    @classmethod
    def setUpTestData(cls):
        from apps.core.pdf import html_to_pdf

        cls.payload = html_to_pdf(INVOICE_HTML, landscape=False)

    def read(self):
        return invoice_reader.read_invoice(self.payload)

    def test_every_field_is_read_from_a_real_pdf(self):
        read = self.read()

        self.assertEqual(read.missing, [])
        self.assertEqual(read.values["number"], "274")
        self.assertEqual(read.values["issued_on"], date(2026, 5, 3))
        self.assertEqual(read.values["due_on"], date(2026, 6, 2))

    def test_the_total_is_the_one_that_includes_vat(self):
        """
        בחשבונית מופיעים שני סכומים שכתוב לידם «סה"כ».

        ההבדל ביניהם הוא מילה אחת, והטעות כאן הייתה מורידה את ההכנסה
        בשיעור המע"מ בלי שאיש ישים לב.
        """
        values = self.read().values

        self.assertEqual(values["amount_total"], Decimal("4720.00"))
        self.assertEqual(values["amount_before_vat"], Decimal("4000.00"))
        self.assertEqual(values["vat_amount"], Decimal("720.00"))

    def test_the_three_amounts_agree(self):
        """המודל פוסל חשבונית שהסכומים שלה אינם מסתדרים."""
        values = self.read().values

        self.assertEqual(
            values["amount_before_vat"] + values["vat_amount"],
            values["amount_total"],
        )

    def test_the_client_is_taken_from_after_the_label(self):
        """
        שם הלקוח נקרא לפי המילה «לכבוד», ולא לפי מספר שורה.

        בעמוד עצמו יושבים גם פרטי קוליס, ושורה קבועה הייתה מביאה
        לפעמים אותם במקום את הלקוח.
        """
        self.assertEqual(
            self.read().values["client_name"], "Example Training Partners",
        )

    def test_the_direction_is_decided_once_from_the_hebrew(self):
        """
        שתי תוכנות הפקה נבדקו, ושתיהן התנהגו הפוך זו מזו.

        אצל האחת העברית יצאה בסדר קריאה והאנגלית הפוכה, ואצל השנייה
        להפך. לכן הכיוון נקבע לפי העברית - שם אפשר לזהות אותו, כי
        «חשבונית מס» הוא צירוף שידוע מראש - והלטינית מקבלת את ההפוך.
        """
        straight = "A.B.C Example Training Partners"
        flipped = "Partners Training Example A.B.C"

        # עברית בסדר קריאה -> הלטינית הפוכה, ויש להחזירה
        self.assertEqual(
            invoice_reader.in_reading_order(flipped, hebrew_is_reversed=False),
            straight,
        )
        # עברית הפוכה -> הלטינית כבר בסדר קריאה
        self.assertEqual(
            invoice_reader.in_reading_order(straight, hebrew_is_reversed=False),
            flipped,
        )
        self.assertEqual(
            invoice_reader.in_reading_order(straight, hebrew_is_reversed=True),
            straight,
        )

    def test_a_hebrew_name_follows_the_hebrew_direction(self):
        self.assertEqual(
            invoice_reader.in_reading_order("חברה לדוגמה בעמ", False),
            "חברה לדוגמה בעמ",
        )
        self.assertEqual(
            invoice_reader.in_reading_order("בעמ לדוגמה חברה", True),
            "חברה לדוגמה בעמ",
        )

    def test_a_file_that_is_not_a_pdf_says_so(self):
        with self.assertRaises(invoice_reader.InvoiceUnreadable) as caught:
            invoice_reader.read_invoice(b"PK\x03\x04 not a pdf")
        self.assertIn("אינו PDF", str(caught.exception))

    def test_a_missing_amount_is_derived_and_not_guessed(self):
        """שיעור המע"מ אינו מונח. סכום שלישי נגזר משניים שנמצאו."""
        values = {"amount_total": Decimal("1180"), "vat_amount": Decimal("180")}
        invoice_reader.fill_in_the_missing_amount(values)

        self.assertEqual(values["amount_before_vat"], Decimal("1000"))


class GettingToTheClassifyScreenTests(TestCase):
    """
    מהדוח אל המקום שבו אפשר לשנות.

    הקלוזאפ הוא מסך קריאה. בלי קישור ממנו, מי שראה שורה שסווגה לא
    נכון היה רואה אותה ולא יכול לגעת בה - ובמיוחד את השורות שנשארו
    ללא סיווג, שהן בדיוק אלה שמחכות להחלטה.
    """

    def setUp(self):
        self.client.force_login(User.objects.create_user(
            username="finance-links", password="a-long-test-password",
            is_staff=True, is_superuser=True, can_view_finance=True,
        ))
        self.car = Category.objects.get(name="רכב", parent__isnull=True)

    def test_the_unclassified_page_links_to_where_they_can_be_classified(self):
        page = self.client.get("/finance/unclassified/")

        self.assertContains(page, "לסיווג ידני של השורות האלה")
        self.assertContains(page, "category__isnull=True")

    def test_a_category_page_links_to_its_own_rows(self):
        page = self.client.get(f"/finance/category/{self.car.pk}/")

        self.assertContains(page, f"category__id__exact={self.car.pk}")

    def test_the_link_actually_opens_a_working_list(self):
        """קישור שמוביל לשגיאה גרוע מאין קישור."""
        page = self.client.get(
            "/admin/finance/transaction/?category__isnull=True"
        )
        self.assertEqual(page.status_code, 200)

    def test_the_loading_screen_links_to_the_categories(self):
        """הקטגוריות ירדו מהתפריט, ולכן צריך דרך להגיע אליהן."""
        page = self.client.get("/admin/finance/sourcefile/", follow=True)

        self.assertContains(page, "/admin/finance/category/")


class DeletingAFileTests(TestCase):
    """
    מחיקת קובץ במסך הניהול.

    שתי בעיות נבדקות כאן. הראשונה: מחיקה אמיתית של קובץ שתנועות
    מצביעות עליו נכשלה בהודעה באנגלית מתוך מסד הנתונים, ולא היה אפשר
    להסיר אותו כלל. השנייה: ‎README‎ מבטיח ששום דבר אינו נמחק באמת,
    ושום מסך לא קרא ל-‎soft_delete()‎, ולכן ההבטחה לא התקיימה.
    """

    LIST = "/admin/finance/sourcefile/"

    def setUp(self):
        self.owner = User.objects.create_user(
            username="finance-delete", password="a-long-test-password",
            is_staff=True, is_superuser=True, can_view_finance=True,
        )
        self.client.force_login(self.owner)

        self.source = SourceFile.objects.create(
            kind=SourceKind.BANK, original_name="מאי.xlsx",
            status=SourceStatus.PARSED,
        )
        self.row = Transaction.objects.create(
            source_file=self.source, source_row=1,
            occurred_on=date(2026, 5, 1), merchant="תחנת דלק",
            direction=Direction.EXPENSE,
            amount=Decimal("200.00"), amount_ils=Decimal("200.00"),
        )

    def _delete(self):
        return self.client.post(self.LIST, {
            "action": "delete_selected",
            "_selected_action": [str(self.source.pk)],
            "post": "yes",
        }, follow=True)

    def test_a_file_with_rows_can_be_deleted(self):
        """קודם לכן המחיקה נחסמה בגלל התנועות שמצביעות על הקובץ."""
        page = self._delete()

        self.assertEqual(page.status_code, 200)
        self.assertFalse(SourceFile.objects.filter(pk=self.source.pk).exists())

    def test_nothing_is_really_erased(self):
        """ההבטחה ב-README: הרשומה מסומנת ונשמרת."""
        self._delete()

        self.source.refresh_from_db()
        self.assertTrue(self.source.is_deleted)
        self.assertIsNotNone(self.source.deleted_at)
        self.assertEqual(self.source.deleted_by, self.owner)

    def test_the_rows_go_with_the_file(self):
        """
        אחרת היה נשאר בדוח מידע שאין לו מקור, והעלאה מחדש של אותו
        קובץ הייתה מכפילה אותו.
        """
        self._delete()

        self.assertFalse(Transaction.objects.filter(pk=self.row.pk).exists())
        self.assertTrue(Transaction.all_objects.filter(pk=self.row.pk).exists())

    def test_the_message_says_how_many_rows_went_with_it(self):
        """בלי זה המחיקה נראית חלקית, ולא ברור אם הדוח התעדכן."""
        page = self._delete()

        self.assertContains(page, "1 התנועות שנקראו")

    def test_uploading_the_same_file_again_does_not_double_count(self):
        """הסיבה שבגללה התנועות נמחקות יחד עם הקובץ."""
        self._delete()
        again = SourceFile.objects.create(
            kind=SourceKind.BANK, original_name="מאי.xlsx",
            status=SourceStatus.PARSED,
        )
        Transaction.objects.create(
            source_file=again, source_row=1,
            occurred_on=date(2026, 5, 1), merchant="תחנת דלק",
            direction=Direction.EXPENSE,
            amount=Decimal("200.00"), amount_ils=Decimal("200.00"),
        )

        self.assertEqual(Transaction.objects.count(), 1)


class InvoicesOnTheLoadingScreenTests(TestCase):
    """
    שלושת סוגי הקבצים נטענים במסך אחד, ולכן נראים במסך אחד.

    חשבונית יושבת בטבלה אחרת מדפי הבנק, ולכן היא לא הופיעה ברשימה
    שמתחת לכפתורים. מי שטען חשבונית חיפש אותה במקום שבו טען אותה,
    ולא מצא.
    """

    LIST = "/admin/finance/sourcefile/"

    def setUp(self):
        self.owner = User.objects.create_user(
            username="finance-loading", password="a-long-test-password",
            is_staff=True, is_superuser=True, can_view_finance=True,
        )
        self.client.force_login(self.owner)

    def _invoice(self, number="301"):
        return Invoice.objects.create(
            number=number, client_name="לקוח לדוגמה",
            issued_on=date(2026, 5, 4),
            amount_before_vat=Decimal("1000.00"),
            vat_amount=Decimal("180.00"),
            amount_total=Decimal("1180.00"),
        )

    def test_an_invoice_shows_where_it_was_uploaded(self):
        self._invoice()

        page = self.client.get(self.LIST)

        self.assertContains(page, "301")
        self.assertContains(page, "לקוח לדוגמה")

    def test_an_invoice_says_it_entered_the_report(self):
        """המסך והדוח חייבים לספר אותו דבר."""
        invoice = self._invoice()
        invoice.sync_transaction()

        page = self.client.get(self.LIST)

        self.assertContains(page, "נכנסה כהכנסה")

    def test_the_table_is_absent_when_there_are_no_invoices(self):
        """טבלה ריקה היא רעש, והמסך אמור להיות קצר."""
        page = self.client.get(self.LIST)

        self.assertNotContains(page, "לרשימה המלאה")

    def test_the_invoice_opens_from_the_screen(self):
        invoice = self._invoice()

        page = self.client.get(self.LIST)

        self.assertContains(page, f"/admin/finance/invoice/{invoice.pk}/change/")


class IncomeDrillDownTests(TestCase):
    """
    הקלוזאפ בדוח הרווח וההפסד, בשני הצדדים.

    שורות ההוצאה היו קישורים ושורות ההכנסה לא, ולכן אי אפשר היה
    לראות מה מרכיב את ההכנסה. זה לא היה שיקול - הקישור פשוט נכתב
    בצד אחד בלבד.
    """

    def setUp(self):
        self.owner = User.objects.create_user(
            username="finance-income", password="a-long-test-password",
            is_staff=True, can_view_finance=True,
        )
        self.client.force_login(self.owner)
        self.income = Category.objects.get(name="הכנסות", parent__isnull=True)

    def test_the_income_line_is_a_link(self):
        Transaction.objects.create(
            occurred_on=date(2026, 5, 10), merchant="לקוח",
            description="חשבונית 300", direction=Direction.INCOME,
            amount=Decimal("5000.00"), amount_ils=Decimal("5000.00"),
            category=self.income, is_confirmed=True,
        )

        page = self.client.get("/finance/?from=2026-05-01&to=2026-05-31")

        self.assertContains(page, f"/finance/category/{self.income.pk}/")

    def test_the_income_closeup_opens(self):
        Transaction.objects.create(
            occurred_on=date(2026, 5, 10), merchant="לקוח",
            description="חשבונית 300", direction=Direction.INCOME,
            amount=Decimal("5000.00"), amount_ils=Decimal("5000.00"),
            category=self.income, is_confirmed=True,
        )

        page = self.client.get(
            f"/finance/category/{self.income.pk}/?from=2026-05-01&to=2026-05-31"
        )

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "חשבונית 300")

    def test_a_subcategory_does_not_get_its_own_line(self):
        """
        כשלקטגוריה תת-קטגוריה אחת פעילה, שתי השורות הראו את אותו
        סכום בדיוק, והדוח נראה כאילו הכול נספר פעמיים.
        """
        fuel = Category.objects.get(name="דלק")
        Transaction.objects.create(
            occurred_on=date(2026, 5, 10), merchant="תחנת דלק",
            direction=Direction.EXPENSE,
            amount=Decimal("200.00"), amount_ils=Decimal("200.00"),
            category=fuel, is_confirmed=True,
        )

        page = self.client.get("/finance/?from=2026-05-01&to=2026-05-31")

        self.assertContains(page, "רכב")
        self.assertNotContains(page, ">דלק<")

    def test_the_category_still_opens_to_the_detail(self):
        """הפירוט לא אבד - הוא עבר למקום שבו קוראים אותו."""
        fuel = Category.objects.get(name="דלק")
        car = Category.objects.get(name="רכב", parent__isnull=True)
        Transaction.objects.create(
            occurred_on=date(2026, 5, 10), merchant="תחנת דלק",
            description="תדלוק", direction=Direction.EXPENSE,
            amount=Decimal("200.00"), amount_ils=Decimal("200.00"),
            category=fuel, is_confirmed=True,
        )

        page = self.client.get(
            f"/finance/category/{car.pk}/?from=2026-05-01&to=2026-05-31"
        )

        self.assertContains(page, "תדלוק")
        self.assertContains(page, "דלק")

    def test_a_row_on_the_parent_adds_no_empty_line(self):
        """
        תנועה שיושבת על קטגוריית האב יצרה שורה בשם «ללא תת-קטגוריה»,
        שאינה אומרת דבר.
        """
        car = Category.objects.get(name="רכב", parent__isnull=True)
        Transaction.objects.create(
            occurred_on=date(2026, 5, 10), merchant="מוסך",
            direction=Direction.EXPENSE,
            amount=Decimal("400.00"), amount_ils=Decimal("400.00"),
            category=car, is_confirmed=True,
        )

        page = self.client.get("/finance/?from=2026-05-01&to=2026-05-31")

        self.assertNotContains(page, "ללא תת-קטגוריה")

    def test_the_parent_sums_its_children(self):
        """השורה היחידה שנותרה חייבת להחזיק את הסכום המלא."""
        fuel = Category.objects.get(name="דלק")
        insurance = Category.objects.get(name="ביטוח רכב")
        for category, amount in [(fuel, "200.00"), (insurance, "800.00")]:
            Transaction.objects.create(
                occurred_on=date(2026, 5, 10), merchant="ספק",
                direction=Direction.EXPENSE,
                amount=Decimal(amount), amount_ils=Decimal(amount),
                category=category, is_confirmed=True,
            )

        report = reporting.profit_and_loss(date(2026, 5, 1), date(2026, 5, 31))

        car = next(l for l in report["expense_lines"] if l.name == "רכב")
        self.assertEqual(car.amount, Decimal("1000.00"))
        self.assertEqual(len(report["expense_lines"]), 1)


class AccrualMonthTests(TestCase):
    """
    הדוח סופר לפי החודש שעליו ההוצאה, לא לפי היום שבו הכסף יצא.

    זו הנקודה שבה דוח שנבנה מדף בנק נשבר: שכר מדריכים משולם בפיגור
    חודש, ביטוח שנתי יוצא בתשלום אחד, וכרטיס טיסה נקנה מראש. בלי
    ההפרדה הזו חודש עם הרבה הדרכות נראה רווחי מדי, והחודש שאחריו
    הפסדי.
    """

    def setUp(self):
        self.source = SourceFile.objects.create(kind=SourceKind.BANK)
        self.salaries = Category.objects.create(
            name="מדריכים", kind=Direction.EXPENSE, order=1,
        )

    def row(self, when, amount, belongs_to=None, **extra):
        return Transaction.objects.create(
            source_file=self.source,
            occurred_on=when, belongs_to=belongs_to,
            description="שכר מדריכים", merchant="שכר מדריכים",
            direction=Direction.EXPENSE,
            amount=amount, amount_ils=amount,
            category=self.salaries, is_confirmed=True, **extra,
        )

    # ------------------------------------------------ ברירת המחדל

    def test_without_a_month_the_bank_date_decides(self):
        """התנהגות קודמת נשמרת: שדה ריק אינו משנה דבר."""
        self.row(date(2026, 12, 10), Decimal("5000.00"))

        december = reporting.totals(date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(december.expense, Decimal("5000.00"))

    # ---------------------------------------------------- ההזזה

    def test_a_shifted_row_leaves_the_month_it_was_paid_in(self):
        self.row(date(2026, 12, 10), Decimal("5000.00"),
                 belongs_to=date(2026, 11, 1))

        december = reporting.totals(date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(december.expense, ZERO_DEC)

    def test_a_shifted_row_lands_in_the_month_it_belongs_to(self):
        self.row(date(2026, 12, 10), Decimal("5000.00"),
                 belongs_to=date(2026, 11, 1))

        november = reporting.totals(date(2026, 11, 1), date(2026, 11, 30))
        self.assertEqual(november.expense, Decimal("5000.00"))

    def test_the_profit_and_loss_follows_the_month_it_belongs_to(self):
        self.row(date(2026, 12, 10), Decimal("5000.00"),
                 belongs_to=date(2026, 11, 1))

        report = reporting.profit_and_loss(date(2026, 11, 1), date(2026, 11, 30))
        names = [line.name for line in report["expense_lines"]]
        self.assertIn("מדריכים", names)

    def test_the_monthly_chart_follows_the_month_it_belongs_to(self):
        self.row(date(2026, 12, 10), Decimal("5000.00"),
                 belongs_to=date(2026, 11, 1))

        series = reporting.monthly_series(date(2026, 11, 1), date(2026, 12, 31))
        per_month = {point.month: point.expense for point in series}
        self.assertEqual(per_month.get(date(2026, 11, 1)), Decimal("5000.00"))
        self.assertEqual(per_month.get(date(2026, 12, 1), ZERO_DEC), ZERO_DEC)

    # ------------------------------------------- היתרה נשארת מזומן

    def test_the_balance_chart_stays_on_the_bank_date(self):
        """
        היתרה היא כמה כסף יש בחשבון ביום מסוים.

        שורה שהוזזה לחודש אחר מביאה איתה יתרה מיום אחר, ולכן גרף
        היתרה חייב להישאר על תאריך הבנק גם כשהדוח עבר לצבירה.
        """
        self.row(date(2026, 12, 10), Decimal("5000.00"),
                 belongs_to=date(2026, 11, 1),
                 balance_after=Decimal("80000.00"))

        in_november = reporting.balance_series(
            date(2026, 11, 1), date(2026, 11, 30),
        )
        in_december = reporting.balance_series(
            date(2026, 12, 1), date(2026, 12, 31),
        )

        self.assertEqual(in_november, [])
        self.assertEqual(
            in_december, [(date(2026, 12, 10), Decimal("80000.00"))],
        )


class MoveToMonthActionTests(TestCase):
    """
    ההזזה הקבוצתית. שורה-שורה זו עבודה שאיש לא יעשה.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username="finance", password="x" * 14,
            is_staff=True, is_superuser=True, can_view_finance=True,
        )
        self.client.force_login(self.user)

        self.source = SourceFile.objects.create(kind=SourceKind.BANK)
        self.rows = [
            Transaction.objects.create(
                source_file=self.source, occurred_on=date(2026, 12, 10),
                description=f"שכר {n}", merchant="שכר מדריכים",
                direction=Direction.EXPENSE,
                amount=Decimal("1000.00"), amount_ils=Decimal("1000.00"),
                is_confirmed=True,
            )
            for n in range(3)
        ]

    def post(self, **extra):
        return self.client.post("/admin/finance/transaction/", {
            "action": "move_to_month",
            "_selected_action": [r.pk for r in self.rows],
            **extra,
        }, follow=True)

    def test_the_screen_asks_which_month(self):
        page = self.post()
        self.assertContains(page, "שייכות לחודש")

    def test_the_rows_move_together(self):
        self.post(apply="1", month="2026-11")

        for row in self.rows:
            row.refresh_from_db()
            self.assertEqual(row.belongs_to, date(2026, 11, 1))

    def test_the_bank_date_is_not_touched(self):
        """ההזזה משנה איך סופרים, לא מה היה."""
        self.post(apply="1", month="2026-11")

        self.rows[0].refresh_from_db()
        self.assertEqual(self.rows[0].occurred_on, date(2026, 12, 10))

    def test_the_message_says_which_month(self):
        page = self.post(apply="1", month="2026-11")
        self.assertContains(page, "11/2026")

    def test_a_month_that_was_not_chosen_is_refused(self):
        page = self.post(apply="1", month="")

        self.assertContains(page, "לא נבחר חודש")
        self.rows[0].refresh_from_db()
        self.assertIsNone(self.rows[0].belongs_to)

    def test_nonsense_is_refused_instead_of_crashing(self):
        page = self.post(apply="1", month="לא תאריך")

        self.assertContains(page, "לא נבחר חודש")
        self.rows[0].refresh_from_db()
        self.assertIsNone(self.rows[0].belongs_to)

    def test_the_shift_can_be_undone(self):
        self.post(apply="1", month="2026-11")
        self.post(apply="1", clear="1")

        for row in self.rows:
            row.refresh_from_db()
            self.assertIsNone(row.belongs_to)


class HistoricalRateTests(TestCase):
    """
    שער של יום מסוים בעבר, ובלי לגעת ברשת בבדיקה.

    הרשת אינה חלק מהבדיקה: בדיקה שתלויה בשירות חיצוני נכשלת ביום
    שהשירות למטה, ואז איש לא מאמין לה.
    """

    def test_a_rate_already_known_is_not_fetched_again(self):
        ExchangeRate.objects.create(
            currency="USD", rate_date=date(2026, 5, 4), rate=Decimal("3.0000"),
        )
        with mock.patch.object(rates_module, "fetch_history") as never:
            found = rates_module.for_date("USD", date(2026, 5, 4))

        never.assert_not_called()
        self.assertEqual(found.rate, Decimal("3.0000"))

    def test_a_day_without_a_rate_falls_back_to_the_one_before(self):
        """הבנק אינו מפרסם בשבת, וחשבונית של שבת עדיין צריכה שער."""
        ExchangeRate.objects.create(
            currency="USD", rate_date=date(2026, 5, 1), rate=Decimal("2.9480"),
        )
        with mock.patch.object(rates_module, "fetch_history", return_value={}):
            found = rates_module.for_date("USD", date(2026, 5, 2))

        self.assertEqual(found.rate_date, date(2026, 5, 1))

    def test_a_fetched_rate_is_stored_for_next_time(self):
        with mock.patch.object(
            rates_module, "fetch_history",
            return_value={date(2026, 5, 4): Decimal("2.9620")},
        ):
            rates_module.for_date("USD", date(2026, 5, 4))

        self.assertTrue(
            ExchangeRate.objects.filter(
                currency="USD", rate_date=date(2026, 5, 4),
            ).exists()
        )

    def test_a_rate_too_old_is_not_used(self):
        """אחרי שבועיים בלי פרסום זה כבר לא חג אלא תקלה."""
        ExchangeRate.objects.create(
            currency="USD", rate_date=date(2026, 1, 1), rate=Decimal("3.0000"),
        )
        with mock.patch.object(rates_module, "fetch_history", return_value={}):
            self.assertIsNone(rates_module.for_date("USD", date(2026, 5, 4)))

    def test_the_network_being_down_does_not_raise(self):
        ExchangeRate.objects.create(
            currency="USD", rate_date=date(2026, 5, 1), rate=Decimal("2.9480"),
        )
        with mock.patch.object(
            rates_module, "fetch_history", side_effect=rates_module.RatesUnavailable("down"),
        ):
            found = rates_module.for_date("USD", date(2026, 5, 4))

        self.assertEqual(found.rate_date, date(2026, 5, 1))

    def test_the_csv_is_read_by_column_name(self):
        """סדר העמודות בתשובה אינו מובטח."""
        text = (
            "SERIES_CODE,OBS_VALUE,TIME_PERIOD,RELEASE_STATUS\n"
            "RER_USD_ILS,2.9620,2026-05-04,YP\n"
            "RER_USD_ILS,2.9440,2026-05-05,YP\n"
        )
        found = rates_module._parse_history(text)

        self.assertEqual(found[date(2026, 5, 4)], Decimal("2.9620"))
        self.assertEqual(found[date(2026, 5, 5)], Decimal("2.9440"))

    def test_a_broken_answer_yields_nothing_instead_of_guessing(self):
        self.assertEqual(rates_module._parse_history(""), {})
        self.assertEqual(rates_module._parse_history("לא CSV בכלל"), {})

    # ------------------------------------------------------ ההמרה

    def test_shekels_are_not_converted(self):
        self.assertEqual(
            rates_module.to_ils(Decimal("100.00"), "ILS", date(2026, 5, 4)),
            (Decimal("100.00"), None, None),
        )

    def test_the_amount_is_multiplied_by_that_day_rate(self):
        ExchangeRate.objects.create(
            currency="USD", rate_date=date(2026, 5, 4), rate=Decimal("3.0000"),
        )
        with mock.patch.object(rates_module, "fetch_history") as never:
            amount, rate, when = rates_module.to_ils(
                Decimal("100.00"), "USD", date(2026, 5, 4),
            )

        never.assert_not_called()
        self.assertEqual(amount, Decimal("300.00"))
        self.assertEqual(rate, Decimal("3.0000"))
        self.assertEqual(when, date(2026, 5, 4))

    def test_no_rate_means_no_amount_instead_of_a_wrong_one(self):
        with mock.patch.object(rates_module, "fetch_history", return_value={}):
            self.assertEqual(
                rates_module.to_ils(Decimal("100.00"), "USD", date(2026, 5, 4)),
                (None, None, None),
            )


class InvoiceInForeignCurrencyTests(TestCase):
    """
    חשבונית בדולר נכנסת לדוח בשקלים של יום ההפקה, ונשארת שם.

    זו הדרישה המרכזית: 100 דולר בשער 3 הם 300 שקל בדוח, והם
    נשארים 300 גם כששער הדולר עולה מחר.
    """

    def setUp(self):
        income = Category.objects.create(
            name="הכנסות", kind=Direction.INCOME, order=1,
        )
        Category.objects.create(
            name="הדרכות", kind=Direction.INCOME, parent=income, order=1,
        )
        ExchangeRate.objects.create(
            currency="USD", rate_date=date(2026, 5, 4), rate=Decimal("3.0000"),
        )

    def invoice(self, **extra):
        values = dict(
            number="2026-500", client_name="לקוח לדוגמה",
            issued_on=date(2026, 5, 4),
            amount_before_vat=Decimal("100.00"),
            vat_amount=Decimal("0.00"),
            amount_total=Decimal("100.00"),
            currency="USD",
        )
        values.update(extra)
        return Invoice.objects.create(**values)

    def test_a_dollar_invoice_enters_the_report_in_shekels(self):
        with mock.patch.object(rates_module, "fetch_history") as never:
            transaction = self.invoice().sync_transaction()

        never.assert_not_called()
        self.assertEqual(transaction.amount, Decimal("100.00"))
        self.assertEqual(transaction.currency, "USD")
        self.assertEqual(transaction.amount_ils, Decimal("300.00"))

    def test_the_rate_is_frozen_on_the_row(self):
        transaction = self.invoice().sync_transaction()

        self.assertEqual(transaction.rate_used, Decimal("3.0000"))
        self.assertEqual(transaction.rate_date, date(2026, 5, 4))

    def test_a_later_rate_does_not_change_an_old_invoice(self):
        """השער של מחר אינו משנה חשבונית של מאי."""
        invoice = self.invoice()
        invoice.sync_transaction()

        ExchangeRate.objects.create(
            currency="USD", rate_date=date(2026, 9, 1), rate=Decimal("4.0000"),
        )
        totals = reporting.totals(date(2026, 5, 1), date(2026, 5, 31))

        self.assertEqual(totals.income, Decimal("300.00"))

    def test_the_report_counts_the_shekel_amount(self):
        self.invoice().sync_transaction()

        totals = reporting.totals(date(2026, 5, 1), date(2026, 5, 31))
        self.assertEqual(totals.income, Decimal("300.00"))

    def test_the_rate_of_the_issue_date_is_used_not_today(self):
        """חשבונית שהופקה במאי מומרת בשער של מאי."""
        ExchangeRate.objects.create(
            currency="USD", rate_date=date(2026, 12, 1), rate=Decimal("3.9000"),
        )
        transaction = self.invoice(issued_on=date(2026, 5, 4)).sync_transaction()

        self.assertEqual(transaction.rate_date, date(2026, 5, 4))
        self.assertEqual(transaction.amount_ils, Decimal("300.00"))

    def test_a_shekel_invoice_carries_no_rate(self):
        transaction = self.invoice(
            number="2026-501", currency="ILS",
        ).sync_transaction()

        self.assertEqual(transaction.rate_used, Decimal("1"))
        self.assertIsNone(transaction.rate_date)
        self.assertEqual(transaction.amount_ils, Decimal("100.00"))

    def test_without_a_rate_the_invoice_stays_out_of_the_report(self):
        """
        ולא נכנסת בסכום שגוי פי שלושה וחצי.

        זו ההחלטה המרכזית כאן: מוטב שההכנסה תחסר ויידעו על כך, מאשר
        שתופיע בסכום לא נכון ואיש לא יבחין.
        """
        with mock.patch.object(rates_module, "fetch_history", return_value={}):
            with self.assertRaises(NoRateForTheDay):
                self.invoice(
                    number="2026-502", issued_on=date(2026, 7, 1),
                ).sync_transaction()

    def test_a_weekend_invoice_says_which_day_the_rate_came_from(self):
        """כדי שלא ייראה שהמערכת המציאה שער."""
        with mock.patch.object(rates_module, "fetch_history", return_value={}):
            transaction = self.invoice(
                number="2026-503", issued_on=date(2026, 5, 9),
            ).sync_transaction()

        self.assertEqual(transaction.rate_date, date(2026, 5, 4))
        self.assertIn("04.05.2026", transaction.notes)
