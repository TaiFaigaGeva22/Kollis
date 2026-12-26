"""
מחיקה במסכי הניהול, כפי שהובטחה: סימון ולא מחיקה.

‎SoftDeleteModel‎ נותן ‎soft_delete()‎, אבל שום מסך ניהול לא קרא לו.
הפעולה «מחיקת הפריטים שנבחרו» של ג'אנגו מוחקת באמת, ולכן קרו שני
דברים: מידע שהובטח שיישמר נמחק, ומחיקה של רשומה שאחרות מצביעות עליה
נכשלה בהודעה באנגלית מתוך מנוע מסד הנתונים.

המחלקה כאן מנתבת את שני מסלולי המחיקה של מסך הניהול אל הסימון.
"""

from django.contrib import admin


class SoftDeleteAdmin:
    """
    מנתב את המחיקה במסך הניהול אל ‎soft_delete()‎.

    שני המסלולים מכוסים: ‎delete_model‎ (כפתור המחיקה בתוך רשומה) ו-
    ‎delete_queryset‎ (הפעולה על כמה רשומות ברשימה). בלי שניהם הייתה
    דרך אחת לעקוף את ההבטחה.
    """

    def get_deleted_objects(self, objs, request):
        """
        מסך האישור של ג'אנגו אוסף מראש את כל מה שהמחיקה תגרור.

        מכיוון שכאן לא נמחק דבר, האיסוף הזה מטעה פעמיים: הוא מציג
        רשומות שלא ייגעו, ורשומה שאחרת מצביעה עליה ב-‎PROTECT‎ נחסמת
        לגמרי - מסך האישור מודיע שאי אפשר למחוק, ו-‎delete_queryset‎
        אפילו לא נקרא. לכן המסך מתאר כאן את הסימון עצמו.
        """
        names = [str(obj) for obj in objs]
        model_count = {self.model._meta.verbose_name_plural: len(names)}
        return names, model_count, set(), []

    def delete_model(self, request, obj):
        obj.soft_delete(by=request.user)

    def delete_queryset(self, request, queryset):
        for obj in queryset:
            obj.soft_delete(by=request.user)

    @admin.display(description="נמחק", boolean=True)
    def was_deleted(self, obj):
        return obj.is_deleted
