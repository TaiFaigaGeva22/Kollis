"""
סידור דף הבית ותפריט הצד לשישה מקטעים.

ממשק הניהול מקבץ מסכים לפי האפליקציה שהם יושבים בה. זו חלוקה
טכנית: «סיכומי אימון» ו«תעודות» הן שתי אפליקציות נפרדות, אך מבחינת
מי שעובד כאן זה אותו דבר - מה שמפיקים בסוף אימון.

כאן החלוקה נקבעת לפי העבודה ולא לפי המבנה. שישה מקטעים, ובכל אחד
רק המסכים שנכנסים אליהם באמת.

תפריט הצד ודף הבית נבנים שניהם מאותה רשימה, ולכן שינוי אחד כאן
מסדר את שניהם.
"""

from __future__ import annotations

from django.contrib import admin

# מסכים שאינם יעד: הם נערכים בתוך המסך של ההורה שלהם, והופעתם
# ברשימה רק מאריכה אותה. הכתובת הישירה נשארת פתוחה.
HIDDEN = {
    "auth.group",                     # קבוצות ההרשאות של ג'נגו, שאינן בשימוש
    "training.trainingassignment",    # נערך בתוך האימון
    "exams.examquestion",             # נערך בתוך המבחן
    "feedback.feedbackassignment",    # נערך בתוך תבנית המשוב
}

# הסדר כאן הוא הסדר שבו המקטעים מופיעים, ובתוך כל מקטע - סדר המסכים.
SECTIONS: list[tuple[str, list[str]]] = [
    ("אימונים ולקוחות", [
        "training.training",
        "training.client",
        "training.project",
        "training.trainee",
        "training.instructor",
        "training.workday",
    ]),
    ("משובים", [
        "feedback.feedbackform",
        "feedback.feedbackresponse",
        "feedback.criterion",
    ]),
    ("מבחנים", [
        "exams.exam",
        "exams.question",
        "exams.examattempt",
    ]),
    ("סיכומים ותעודות", [
        "summaries.trainingsummary",
        "certificates.certificatetemplate",
    ]),
    # שני מסכים בלבד. תנועות, חשבוניות וקטגוריות נגישים מתוכם:
    # התנועות מתוך הקובץ שממנו נקראו ומתוך הדשבורד, החשבוניות
    # ממסך הטעינה, והקטגוריות הן הגדרה שנוגעים בה פעם אחת.
    ("כספים", [
        "finance.sourcefile",
    ]),
    ("הגדרות", [
        "training.course",
        "training.trainingtype",
        "training.vehicle",
        "core.user",
        "core.companyprofile",
        "core.auditlog",
    ]),
]


def _key(entry: dict) -> str:
    return f"{entry['app_label']}.{entry['object_name'].lower()}"


def grouped_app_list(request, app_label=None):
    """
    מחזיר את המסכים מסודרים לפי המקטעים שלמעלה.

    מסך שאינו מופיע באף מקטע אינו נעלם: הוא נספח ל«הגדרות». כך
    מודל חדש שיתווסף בעתיד יהיה גלוי גם אם איש לא יזכור לעדכן את
    הקובץ הזה.

    בתוך מסך של אפליקציה אחת (כשג'נגו מבקש app_label מסוים) הרשימה
    המקורית מוחזרת כפי שהיא, כדי לא לשבור את ניווט ברירת המחדל.
    """
    original = admin.AdminSite.get_app_list(admin.site, request, app_label)
    if app_label:
        return original

    available = {}
    for app in original:
        for model in app["models"]:
            entry = dict(model)
            entry["app_label"] = app["app_label"]
            available[_key(entry)] = entry

    for key in HIDDEN:
        available.pop(key, None)

    sections = []
    for title, keys in SECTIONS:
        models = [available.pop(k) for k in keys if k in available]
        if models:
            sections.append({
                "name": title,
                "app_label": "kollis-" + str(len(sections)),
                "app_url": models[0].get("admin_url") or "",
                "has_module_perms": True,
                "models": models,
            })

    if getattr(request.user, "sees_finance", False):
        finance = next((s for s in sections if s["name"] == "כספים"), None)
        if finance:
            # הדשבורד אינו טבלה ולכן ממשק הניהול אינו מכיר אותו. הוא
            # נוסף כאן ידנית, בראש המקטע, כי הוא המסך שנכנסים אליו.
            finance["models"].insert(0, {
                "name": "דשבורד",
                "object_name": "FinanceDashboard",
                "admin_url": "/finance/",
                "add_url": None,
                "view_only": True,
                "perms": {"add": False, "change": False, "delete": False, "view": True},
            })

    leftovers = sorted(available.values(), key=lambda m: m["name"])
    if leftovers:
        settings_section = next(
            (s for s in sections if s["name"] == "הגדרות"), None,
        )
        if settings_section:
            settings_section["models"].extend(leftovers)
        else:
            sections.append({
                "name": "הגדרות",
                "app_label": "kollis-rest",
                "app_url": "",
                "has_module_perms": True,
                "models": leftovers,
            })

    return sections


def install() -> None:
    """מחליף את בניית הרשימה של ממשק הניהול בזו שלמעלה."""
    admin.site.get_app_list = grouped_app_list
