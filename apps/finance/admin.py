"""
מסכי הניהול של המודול הפיננסי.

כל מסך כאן יושב מאחורי שער אחד: ‎FinanceGated‎. השער בודק את הדגל
«רשאי לראות נתונים פיננסיים» ואינו מכבד מנהל-על, לפי ההחלטה שהתקבלה.
מי שאין לו את הדגל אינו רואה את המקטע בדף הבית, ואינו מגיע למסך גם
בהקלדה ישירה של הכתובת.

זו סטייה מכוונת מהתנהגות ג'נגו, שבה מנהל-על רואה הכל. היא נדרשה
במפורש, ולכן היא מאומתת בבדיקות ולא רק מתועדת כאן.
"""

from datetime import date
from decimal import Decimal

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.template.response import TemplateResponse
from django.utils.html import format_html

from apps.core.admin_utils import AMBER, GREEN, GREY, RED, tag

from apps.core.admin_mixins import SoftDeleteAdmin

from . import classify, invoice_reader, rates
from .models import (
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


class FinanceGated(SoftDeleteAdmin, admin.ModelAdmin):
    """
    שער הגישה לכל מסך פיננסי.

    ‎has_module_permission‎ מסתיר את המקטע כולו מדף הבית.
    שאר הבדיקות חוסמות את המסכים עצמם, גם בכתובת ישירה.
    """

    @staticmethod
    def _sees(request) -> bool:
        return bool(getattr(request.user, "sees_finance", False))

    def has_module_permission(self, request):
        return self._sees(request)

    def has_view_permission(self, request, obj=None):
        return self._sees(request)

    def has_add_permission(self, request):
        return self._sees(request)

    def has_change_permission(self, request, obj=None):
        return self._sees(request)

    def has_delete_permission(self, request, obj=None):
        return self._sees(request)


class HiddenFromTheMenu:
    """
    מסך שקיים אך אינו מופיע ברשימה.

    שערי מטבע וכללי סיווג הם מנגנון שעובד מאליו, לא מקום שנכנסים
    אליו. הם מוצגים בתוך הדשבורד ובתוך מסך הסיווג, ולכן אין סיבה
    שיתפסו שורה בתפריט. הכתובת הישירה נשארת פתוחה למי שצריך.
    """

    def get_model_perms(self, request):
        return {}


def category_tree() -> list[dict]:
    """
    הקטגוריות כעץ, לתפריט הבחירה.

    מיון במסד לפי ‎parent__order‎ היה מציב את כל הקטגוריות הראשיות
    ראשונות ואת כל תתי-הקטגוריות אחריהן, כי לראשית אין הורה. העץ
    נבנה כאן, כדי שכל תת-קטגוריה תופיע תחת שלה.

    ההוצאות קודמות: הן רוב השורות שמסווגים.
    """
    active = Category.objects.filter(is_active=True, deleted_at__isnull=True)
    roots = [c for c in active if c.parent_id is None]
    roots.sort(key=lambda c: (c.kind != Direction.EXPENSE, c.order, c.name))

    children: dict[int, list[Category]] = {}
    for category in active:
        if category.parent_id:
            children.setdefault(category.parent_id, []).append(category)

    return [
        {
            "root": root,
            "children": sorted(
                children.get(root.pk, []), key=lambda c: (c.order, c.name),
            ),
        }
        for root in roots
    ]


def shekels(value) -> str:
    if value is None:
        return "-"
    return f"{value:,.2f} ₪"


# ---------------------------------------------------------------- קטגוריות

class ChildCategoryInline(admin.TabularInline):
    model = Category
    fk_name = "parent"
    extra = 0
    fields = ("name", "order", "is_active", "notes")
    verbose_name = "תת-קטגוריה"
    verbose_name_plural = "תת-קטגוריות"


@admin.register(Category)
class CategoryAdmin(HiddenFromTheMenu, FinanceGated):
    list_display = ("name", "side", "under", "children_count", "active")
    list_filter = ("kind", "is_active")
    search_fields = ("name", "notes")
    inlines = [ChildCategoryInline]
    fieldsets = (
        (None, {
            "fields": ("name", "kind", "parent", "order", "is_active", "notes"),
            "description": "ביטוח רכב נרשם תחת «רכב». כל ביטוח אחר תחת "
                           "«ביטוחים». יש שתי רמות בלבד.",
        }),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("parent")

    @admin.display(description="צד הדוח", ordering="kind")
    def side(self, obj):
        color = GREEN if obj.kind == Direction.INCOME else RED
        return tag(obj.get_kind_display(), color)

    @admin.display(description="תחת", ordering="parent__name")
    def under(self, obj):
        return obj.parent.name if obj.parent_id else tag("קטגוריה ראשית", GREY)

    @admin.display(description="תת-קטגוריות")
    def children_count(self, obj):
        if obj.parent_id:
            return "-"
        return obj.children.filter(deleted_at__isnull=True).count()

    @admin.display(description="פעילה", boolean=True, ordering="is_active")
    def active(self, obj):
        return obj.is_active


# ------------------------------------------------------------ קבצי מקור

@admin.register(SourceFile)
class SourceFileAdmin(FinanceGated):
    change_list_template = "admin/finance/sourcefile_changelist.html"
    list_display = ("__str__", "state", "what_happened", "rows_read",
                    "rows_link", "uploaded_by")
    list_filter = ("kind", "status")
    search_fields = ("original_name", "parse_notes")
    readonly_fields = ("content_hash", "rows_read", "parse_notes", "uploaded_by")
    actions = ["reread"]
    fieldsets = (
        ("הקובץ", {
            "fields": ("kind", "upload", "original_name"),
            "description": "המסך הזה קורא דפי עובר ושב ופירוטי כרטיס אשראי. "
                           "חשבונית נוספת במסך «חשבוניות», שם מצרפים את "
                           "ה-PDF וממלאים ארבעה שדות.<br>"
                           "סוג הקובץ אינו קישוט: חיוב מרוכז של חברת האשראי "
                           "מופיע גם בעובר ושב וגם בפירוט הכרטיס. בלי הסוג, "
                           "כל הוצאה בכרטיס הייתה נספרת פעמיים.",
        }),
        ("התקופה", {"fields": ("period_start", "period_end")}),
        ("מה נקרא", {
            "fields": ("status", "rows_read", "parse_notes", "content_hash",
                       "uploaded_by"),
        }),
    )

    def changelist_view(self, request, extra_context=None):
        """
        החשבוניות מוצגות באותו מסך, אף שהן טבלה אחרת.

        חשבונית אינה קובץ של תנועות אלא רשומת הכנסה אחת, ולכן היא
        אינה יכולה לשבת באותה רשימה. אבל מי שטען שלושה סוגי קבצים
        מצפה לראות את שלושתם במקום שבו טען אותם, ולא לחפש מסך נוסף.
        """
        invoices = Invoice.objects.order_by("-issued_on", "-pk")[:10]
        extra_context = {
            **(extra_context or {}),
            "recent_invoices": invoices,
            "invoice_count": Invoice.objects.count(),
        }
        return super().changelist_view(request, extra_context)

    # מחיקת קובץ לוקחת איתה את מה שנקרא ממנו. בלי זה היה נשאר בדוח
    # מידע שאין לו עוד מקור, והעלאה מחדש של אותו קובץ הייתה מכפילה אותו.
    def _remove(self, request, source):
        rows = Transaction.objects.filter(source_file=source)
        count = rows.count()
        for row in rows:
            row.soft_delete(by=request.user)
        source.soft_delete(by=request.user)
        return count

    def delete_model(self, request, obj):
        count = self._remove(request, obj)
        if count:
            self.message_user(
                request,
                f"נמחקו גם {count} התנועות שנקראו מהקובץ. "
                f"אפשר להעלות אותו מחדש בלי שהשורות ייספרו פעמיים.",
                messages.INFO,
            )

    def delete_queryset(self, request, queryset):
        total = sum(self._remove(request, source) for source in queryset)
        if total:
            self.message_user(
                request,
                f"נמחקו גם {total} התנועות שנקראו מהקבצים. "
                f"אפשר להעלות אותם מחדש בלי שהשורות ייספרו פעמיים.",
                messages.INFO,
            )

    @admin.display(description="מצב", ordering="status")
    def state(self, obj):
        colors = {
            SourceStatus.UPLOADED: GREY,
            SourceStatus.PARSED: AMBER,
            SourceStatus.CONFIRMED: GREEN,
            SourceStatus.FAILED: RED,
        }
        return tag(obj.get_status_display(), colors.get(obj.status, GREY))

    @admin.display(description="מה קרה")
    def what_happened(self, obj):
        """
        שורת ההסבר, בתוך הרשימה עצמה.

        הסיבה לכישלון נשמרה תמיד, אבל רק בתוך הקובץ. מי שראה «הקריאה
        נכשלה» ברשימה לא ידע למה, ולא ידע שיש לאן ללחוץ.
        """
        if not obj.parse_notes:
            return tag("טרם נקרא", GREY)
        first = obj.parse_notes.strip().splitlines()[0]
        short = first if len(first) <= 90 else first[:88] + "…"
        if obj.status == SourceStatus.FAILED:
            return format_html(
                '<span title="{}" style="color:{}">{}</span>',
                obj.parse_notes, RED, short,
            )
        return format_html('<span title="{}">{}</span>', obj.parse_notes, short)

    @admin.display(description="התנועות")
    def rows_link(self, obj):
        """
        הדרך להגיע לשורות של קובץ מסוים.

        מסך התנועות ירד מהתפריט - הוא ארוך מדי מכדי להיכנס אליו
        בשלמותו - ולכן נכנסים אליו דרך הקובץ שממנו הן נקראו.
        """
        if not obj.rows_read:
            return tag("אין", GREY)
        url = (f"/admin/finance/transaction/"
               f"?source_file__id__exact={obj.pk}")
        return format_html(
            '<a href="{}">לצפייה ב-{} תנועות</a>', url, obj.rows_read,
        )

    # -- הקריאה עצמה -------------------------------------------

    def get_form(self, request, obj=None, **kwargs):
        """
        בהוספה מוצעים רק הסוגים שיש להם קורא.

        «חשבונית» הופיעה ברשימה אך שום דבר לא קרא אותה, ומי שבחר בה
        קיבל שורה שלא עושה דבר. בעריכת שורה קיימת הסוגים נשארים
        מלאים, כדי שערך שכבר נשמר יוצג כפי שהוא.
        """
        form = super().get_form(request, obj, **kwargs)
        if obj is None and "kind" in form.base_fields:
            form.base_fields["kind"].choices = [
                (SourceKind.BANK, SourceKind.BANK.label),
                (SourceKind.CARD, SourceKind.CARD.label),
            ]
        return form

    def save_model(self, request, obj, form, change):
        """
        קובץ חדש נקרא מיד עם השמירה.

        מי שמעלה קובץ מצפה שמשהו יקרה, ולא שיצטרך לזכור ללחוץ על
        פעולה נוספת. אם הקריאה נכשלת, הקובץ נשאר ונשמרת הסיבה.
        """
        if not obj.uploaded_by_id:
            obj.uploaded_by = request.user
        super().save_model(request, obj, form, change)

        if obj.upload and obj.status == SourceStatus.UPLOADED:
            self._read(request, obj)

    @admin.action(description="קריאה מחדש של הקבצים שנבחרו")
    def reread(self, request, queryset):
        for source in queryset:
            self._read(request, source)

    def _read(self, request, source):
        from .ingest import IngestError, ingest

        try:
            result = ingest(source)
        except IngestError as problem:
            source.status = SourceStatus.FAILED
            source.parse_notes = str(problem)
            source.save(update_fields=["status", "parse_notes"])
            self.message_user(
                request, f"{source}: {problem}", level=messages.ERROR,
            )
            return
        except Exception as problem:  # noqa: BLE001 - הסיבה נשמרת למשתמש
            source.status = SourceStatus.FAILED
            source.parse_notes = f"הקריאה נכשלה: {problem}"
            source.save(update_fields=["status", "parse_notes"])
            self.message_user(
                request,
                f"{source}: הקריאה נכשלה. הפירוט נשמר בשדה «הערות הקריאה».",
                level=messages.ERROR,
            )
            return

        self.message_user(
            request,
            f"{source}: {result.created} תנועות נקראו ונכנסו לדוח. "
            f"נותר לסווג אותן לקטגוריות.",
            level=messages.SUCCESS if result.created else messages.WARNING,
        )


# ---------------------------------------------------------------- תנועות

@admin.register(Transaction)
class TransactionAdmin(HiddenFromTheMenu, FinanceGated):
    list_display = (
        "occurred_on", "counts_in", "description", "merchant", "side",
        "sum_ils", "category", "state",
    )
    list_filter = (
        "direction", "is_confirmed", "is_excluded", "currency",
        "category", "source_file__kind",
    )
    list_select_related = ("category", "source_file")
    search_fields = ("description", "merchant", "reference", "notes")
    date_hierarchy = "occurred_on"
    autocomplete_fields = ("category",)
    readonly_fields = ("source_file", "source_row", "rate_used", "rate_date")
    actions = ["classify_rows", "apply_learned_rules", "confirm_rows",
               "move_to_month"]
    fieldsets = (
        ("התנועה", {
            "fields": ("occurred_on", "belongs_to", "description", "merchant",
                       "reference", "direction"),
            "description": "הדוח סופר את התנועה לפי «שייך לחודש». כשהשדה ריק "
                           "הוא סופר אותה לפי התאריך בבנק.",
        }),
        ("הסכום", {
            "fields": ("amount", "currency", "amount_ils", "rate_used",
                       "rate_date", "balance_after"),
            "description": "השער נשמר על התנועה ואינו מחושב מחדש. דוח של "
                           "מאי ייראה היום בדיוק כפי שנראה במאי.",
        }),
        ("הסיווג", {"fields": ("category", "issuer_sector")}),
        ("מצב", {
            "fields": ("is_confirmed", "is_excluded", "excluded_reason", "notes"),
            "description": "שורה שנקראה מקובץ נכנסת לדוח מיד. להוציא אותה "
                           "ממנו - להסיר את הסימון «נכללת בדוח».",
        }),
        ("המקור", {"fields": ("source_file", "source_row")}),
    )

    @admin.display(description="נספרת בחודש", ordering="belongs_to")
    def counts_in(self, obj):
        """
        באיזה חודש השורה נספרת בדוח, ולמה.

        כשהתאריכים זהים אין מה לומר, ועמודה שחוזרת על התאריך שלצידה
        רק מעמיסה. היא מדברת רק כשהשורה הוזזה.
        """
        if obj.belongs_to is None:
            return "-"
        moved = tag(f"{obj.belongs_to:%m/%Y}", AMBER)
        return moved

    @admin.display(description="צד", ordering="direction")
    def side(self, obj):
        color = GREEN if obj.direction == Direction.INCOME else RED
        return tag(obj.get_direction_display(), color)

    @admin.display(description="בשקלים", ordering="amount_ils")
    def sum_ils(self, obj):
        text = shekels(obj.amount_ils)
        if obj.currency != "ILS":
            text = f"{text} ({obj.amount:,.2f} {obj.currency})"
        return text

    @admin.display(description="מצב")
    def state(self, obj):
        if obj.is_excluded:
            return tag("מוחרגת", GREY)
        if not obj.is_confirmed:
            return tag("ממתינה לאישור", AMBER, bold=True)
        if not obj.category_id:
            return tag("אושרה, ללא סיווג", AMBER)
        return tag("בדוח", GREEN)

    @admin.action(description="אישור השורות שנבחרו, והכנסתן לדוח")
    def confirm_rows(self, request, queryset):
        updated = queryset.filter(is_confirmed=False).update(is_confirmed=True)
        self.message_user(request, f"{updated} שורות אושרו ונכנסו לדוח.")

    # -- סיווג ---------------------------------------------------

    def save_model(self, request, obj, form, change):
        """
        סיווג שנקבע ביד נלמד מיד, וסכום במטבע זר מומר לפי יומו.

        בלי זה היה צריך לסווג את «פז» מחדש בכל חודש. הלמידה קורית
        בשקט ומדווחת בהודעה, כדי שיהיה ברור שהמערכת זוכרת.

        ההמרה נעשית רק כשלא הוזן סכום שקלי משלו: מי שיודע כמה בדיוק
        חויב בפועל - למשל מדף הבנק - גובר על כל חישוב לפי שער.
        """
        converted = None
        if obj.currency != "ILS" and not obj.rate_date:
            typed_it = "amount_ils" in getattr(form, "changed_data", [])
            if not typed_it or obj.amount_ils == obj.amount:
                in_shekels, rate_used, rate_date = rates.to_ils(
                    obj.amount, obj.currency, obj.occurred_on,
                )
                if in_shekels is None:
                    self.message_user(
                        request,
                        f"אין שער ל-{obj.currency} ליום "
                        f"{obj.occurred_on:%d.%m.%Y}. הסכום השקלי נשאר כפי "
                        f"שהוא, וכדאי לתקן אותו ביד.",
                        level=messages.WARNING,
                    )
                else:
                    obj.amount_ils = in_shekels
                    obj.rate_used = rate_used
                    obj.rate_date = rate_date
                    converted = (in_shekels, rate_used, rate_date)

        super().save_model(request, obj, form, change)

        if converted:
            in_shekels, rate_used, rate_date = converted
            self.message_user(
                request,
                f"{obj.amount:,.2f} {obj.currency} הומרו ל-{in_shekels:,.2f} "
                f"ש\"ח לפי שער {rate_used} מיום {rate_date:%d.%m.%Y}. "
                f"השער נשמר על התנועה ולא ישתנה.",
            )

        if obj.category_id and "category" in getattr(form, "changed_data", []):
            rule = classify.learn(obj, obj.category)
            if rule:
                self.message_user(
                    request,
                    f"נלמד: כל תנועה שבה מופיע «{rule.pattern}» תסווג "
                    f"מעתה ל«{rule.category}».",
                )

    @admin.action(description="העברת השורות שנבחרו לחודש אחר בדוח")
    def move_to_month(self, request, queryset):
        """
        מזיזה הרבה שורות לחודש שעליו הן, בפעולה אחת.

        שכר מדריכים משולם בפיגור חודש, ולכן כל שורות השכר של חודש
        שלם צריכות אותה הזזה. שורה-שורה זו עבודה שאיש לא יעשה, ואז
        הדוח נשאר שגוי.

        מסך ביניים כמו בסיווג: הפעולה צריכה לדעת לאיזה חודש, ושורת
        הפעולות לא יכולה לשאול.
        """
        selected = request.POST.getlist(admin.helpers.ACTION_CHECKBOX_NAME)

        if "apply" in request.POST:
            if request.POST.get("clear"):
                count = queryset.update(belongs_to=None)
                self.message_user(
                    request,
                    f"{count} שורות חזרו להיספר לפי התאריך בבנק.",
                )
                return None

            raw = (request.POST.get("month") or "").strip()
            try:
                year, month = (int(part) for part in raw.split("-"))
                target = date(year, month, 1)
            except (ValueError, TypeError):
                self.message_user(
                    request, "לא נבחר חודש.", level=messages.ERROR,
                )
                return None

            count = queryset.update(belongs_to=target)
            self.message_user(
                request,
                f"{count} שורות נספרות מעתה בחודש {target:%m/%Y}, "
                f"ולא לפי התאריך שבו הכסף יצא.",
            )
            return None

        return TemplateResponse(request, "admin/finance/move_to_month.html", {
            **self.admin_site.each_context(request),
            "title": "לאיזה חודש השורות האלה שייכות",
            "queryset": queryset,
            "count": queryset.count(),
            "selected": selected,
            "action_checkbox_name": admin.helpers.ACTION_CHECKBOX_NAME,
        })

    @admin.action(description="סיווג השורות שנבחרו לקטגוריה אחת")
    def classify_rows(self, request, queryset):
        """
        מסווג הרבה שורות בבת אחת, ולומד מהן אם ביקשו.

        מסך ביניים ולא בחירה בשורת הפעולות: הפעולה צריכה לקבל שני
        פרטים - לאיזו קטגוריה, והאם לזכור - ושורת הפעולות מקבלת רק
        אחד.
        """
        selected = request.POST.getlist(admin.helpers.ACTION_CHECKBOX_NAME)

        if "apply" in request.POST:
            category = Category.objects.filter(
                pk=request.POST.get("category") or 0
            ).first()
            if category is None:
                self.message_user(
                    request, "לא נבחרה קטגוריה.", level=messages.ERROR,
                )
                return None

            remember = bool(request.POST.get("remember"))
            learned = set()
            for transaction in queryset:
                transaction.category = category
                transaction.save(update_fields=["category"])
                if remember:
                    rule = classify.learn(transaction, category)
                    if rule:
                        learned.add(rule.pattern)

            note = f"{queryset.count()} שורות סווגו ל«{category}»."
            if learned:
                note += f" נלמדו {len(learned)} סימני היכר לפעם הבאה."
            self.message_user(request, note)
            return None

        return TemplateResponse(request, "admin/finance/classify.html", {
            **self.admin_site.each_context(request),
            "title": "סיווג השורות שנבחרו",
            "queryset": queryset,
            "count": queryset.count(),
            "groups": category_tree(),
            "selected": selected,
            "action_checkbox_name": admin.helpers.ACTION_CHECKBOX_NAME,
        })

    @admin.action(description="סיווג אוטומטי לפי מה שהמערכת יודעת")
    def apply_learned_rules(self, request, queryset):
        """
        מריץ את שלושת מקורות הידע על השורות שנבחרו.

        ההודעה מפרטת ממה הגיע כל סיווג, כי סיווג לפי ענף הוא גס יותר
        מכלל שנלמד, ומי שקורא צריך לדעת כמה מהתוצאה נשענת על מה.
        """
        counts = classify.auto_classify(queryset)

        if counts["total"]:
            parts = []
            if counts["rule"]:
                parts.append(f"{counts['rule']} לפי כללים שנלמדו")
            if counts["instructor"]:
                parts.append(f"{counts['instructor']} כתשלום למדריך")
            if counts["sector"]:
                parts.append(f"{counts['sector']} לפי ענף חברת האשראי")
            self.message_user(
                request,
                f"{counts['total']} שורות סווגו: {', '.join(parts)}.",
            )
        else:
            self.message_user(
                request,
                "אף שורה לא סווגה. או שכולן כבר מסווגות, או שאין לשורות "
                "האלה סימן היכר מוכר - סיווג אחד ביד מלמד את המערכת.",
                level=messages.WARNING,
            )

        missing = counts.get("sectors_without_a_category") or {}
        if missing:
            listed = ", ".join(
                f"«{sector}» ({count})"
                for sector, count in sorted(missing.items(), key=lambda p: -p[1])
            )
            self.message_user(
                request,
                f"לענפים האלה אין קטגוריה מתאימה, ולכן השורות שלהם נשארו "
                f"ללא סיווג: {listed}.",
                level=messages.WARNING,
            )


# ------------------------------------------------------------- חשבוניות

# ------------------------------------------------------------- חשבוניות

class InvoiceForm(forms.ModelForm):
    """
    הטופס שקורא את החשבונית במקום שיקלידו אותה.

    שבעת השדות אינם נדרשים בטופס עצמו, כי הם נקראים מה-PDF. מה שלא
    נקרא נדרש בהודעה שאומרת בדיוק אילו שדות חסרים, ולא בשבע שגיאות
    נפרדות שאינן מסבירות למה הן שם.

    הערך שנקרא הוא טיוטה: הוא מוצג בטופס, ומי שמעלה את הקובץ רואה
    אותו לפני השמירה, ורק אז ההכנסה נרשמת.
    """

    READ_FROM_THE_FILE = (
        "number", "client_name", "issued_on", "due_on",
        "amount_before_vat", "vat_amount", "amount_total",
    )

    class Meta:
        model = Invoice
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.read_from_the_file: list[str] = []
        self.could_not_read = ""

        for name in self.READ_FROM_THE_FILE:
            if name in self.fields:
                self.fields[name].required = False

    def clean(self):
        cleaned = super().clean()
        document = cleaned.get("document")

        # רק קובץ שהועלה עכשיו נקרא. חשבונית שנפתחת לעריכה מחזיקה
        # קובץ שכבר נקרא, ואין טעם לקרוא אותו שוב בכל שמירה.
        if hasattr(document, "read"):
            try:
                payload = document.read()
                document.seek(0)
                read = invoice_reader.read_invoice(payload)
            except invoice_reader.InvoiceUnreadable as problem:
                self.could_not_read = str(problem)
            else:
                for name, value in read.values.items():
                    if not cleaned.get(name):
                        cleaned[name] = value
                        self.read_from_the_file.append(name)

        required = ("number", "client_name", "issued_on", "amount_total")
        missing = [
            str(self.fields[name].label or name)
            for name in required if not cleaned.get(name)
        ]
        if missing:
            opening = self.could_not_read or "לא כל הפרטים נקראו מהקובץ."
            raise ValidationError(
                f"{opening} יש למלא ידנית: {', '.join(missing)}."
            )

        # המע"מ והסכום לפני מע"מ נגזרים זה מזה. המודל בודק שהשלושה
        # מסתדרים, ולכן השלמה חלקית הייתה נפסלת שם בלי הסבר.
        invoice_reader.fill_in_the_missing_amount(cleaned)
        cleaned.setdefault("amount_before_vat", cleaned.get("amount_total"))
        cleaned.setdefault("vat_amount", Decimal("0"))
        return cleaned


@admin.register(Invoice)
class InvoiceAdmin(HiddenFromTheMenu, FinanceGated):
    list_display = ("number", "client_name", "issued_on", "total", "in_report")
    list_filter = ("currency",)
    search_fields = ("number", "client_name", "notes")
    date_hierarchy = "issued_on"
    form = InvoiceForm
    readonly_fields = ("transaction",)
    fieldsets = (
        ("החשבונית", {
            "fields": ("document", "number", "client_name", "issued_on",
                       "due_on"),
            "description": "לצרף את ה-PDF ולשמור. המספר, הלקוח, התאריכים "
                           "והסכומים נקראים מהקובץ עצמו. מה שלא נקרא "
                           "יידרש בהודעה, ומה שנקרא אפשר לתקן כאן.",
        }),
        ("הסכומים", {
            "fields": ("amount_before_vat", "vat_amount", "amount_total",
                       "currency"),
            "description": "נקראים מהחשבונית. הסכום הכולל נבדק מול הסכום "
                           "לפני מע\"מ ועוד המע\"מ.",
        }),
        ("בדוח", {
            "fields": ("transaction", "notes"),
            "description": "ההכנסה נרשמת בתאריך ההפקה, מיד עם השמירה.",
        }),
    )

    @admin.display(description="סך הכל", ordering="amount_total")
    def total(self, obj):
        return shekels(obj.amount_total)

    def save_model(self, request, obj, form, change):
        """
        חשבונית ששולמה נכנסת לדוח מיד, והכפילות מול הבנק מוחרגת.

        בלי זה היה צריך לזכור שני צעדים נוספים אחרי כל חשבונית, ואחד
        מהם - מניעת הספירה הכפולה - אינו דבר שמישהו זוכר לבדוק.
        """
        super().save_model(request, obj, form, change)

        read = getattr(form, "read_from_the_file", [])
        if read:
            names = ", ".join(
                str(form.fields[name].label or name) for name in read
            )
            self.message_user(
                request,
                f"נקרא מהקובץ: {names}. כדאי לוודא מול החשבונית עצמה.",
            )

        try:
            transaction = obj.sync_transaction()
        except NoRateForTheDay as problem:
            self.message_user(
                request,
                f"החשבונית נשמרה, אך לא נכנסה לדוח: {problem} בלי שער אי "
                f"אפשר להמיר את הסכום לשקלים, ולהכניס אותו כמו שהוא היה "
                f"מעוות את הדוח. לשמור שוב כשהחיבור לבנק ישראל חוזר.",
                level=messages.WARNING,
            )
            return

        if transaction is None:
            self.message_user(
                request,
                "החשבונית נשמרה, אך לא נכנסה לדוח: חסר תאריך הפקה.",
            )
            return

        duplicate = obj.exclude_the_matching_bank_row()
        note = f"החשבונית נכנסה לדוח כהכנסה בתאריך {obj.issued_on:%d.%m.%Y}."
        # תנועה בשקלים נושאת שער 1, ולכן התאריך הוא מה שמעיד על המרה
        if transaction.rate_date:
            note += (f" {obj.amount_total:,.2f} {obj.currency} הומרו ל-"
                     f"{transaction.amount_ils:,.2f} ש\"ח לפי שער "
                     f"{transaction.rate_used} מיום "
                     f"{transaction.rate_date:%d.%m.%Y}. השער נשמר על "
                     f"התנועה ולא ישתנה.")
        if duplicate:
            note += (" שורת הזכות המקבילה בדף הבנק הוחרגה, כדי שההכנסה "
                     "לא תיספר פעמיים.")
        self.message_user(request, note)

    @admin.display(description="בדוח")
    def in_report(self, obj):
        if obj.transaction_id:
            return tag("נספרת", GREEN)
        return tag("לא נספרת", GREY)


# --------------------------------------------------------- שערי מטבע

@admin.register(ExchangeRate)
class ExchangeRateAdmin(HiddenFromTheMenu, FinanceGated):
    list_display = ("rate_date", "currency", "rate", "fetched_from")
    list_filter = ("currency",)
    date_hierarchy = "rate_date"


# ------------------------------------------------------- כללי סיווג

@admin.register(ClassificationRule)
class ClassificationRuleAdmin(HiddenFromTheMenu, FinanceGated):
    list_display = ("pattern", "category", "hits", "is_active")
    list_filter = ("is_active", "category")
    search_fields = ("pattern",)
    autocomplete_fields = ("category",)
    fieldsets = (
        (None, {
            "fields": ("pattern", "category", "hits", "is_active"),
            "description": "כלל נוצר מתיקון: מי שמסווג «פז» לדלק, מלמד את "
                           "המערכת להציע זאת בפעם הבאה. ההצעה תמיד ניתנת "
                           "לדחייה.",
        }),
    )
    readonly_fields = ("hits",)
