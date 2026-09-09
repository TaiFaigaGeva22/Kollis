"""
שומר את המשתמש המחובר בהקשר של הבקשה הנוכחית, כדי שרישום ביומן הפעולות
יוכל לדעת מי ביצע פעולה גם מקוד שלא מקבל את הבקשה ישירות.
"""

from contextvars import ContextVar

from django.http import HttpResponse

_current_user: ContextVar = ContextVar("kollis_current_user", default=None)
_current_ip: ContextVar = ContextVar("kollis_current_ip", default=None)


def get_current_user():
    return _current_user.get()


def get_current_ip():
    return _current_ip.get()


def client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


class AuditActorMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        user_token = _current_user.set(user if getattr(user, "is_authenticated", False) else None)
        ip_token = _current_ip.set(client_ip(request))
        try:
            return self.get_response(request)
        finally:
            _current_user.reset(user_token)
            _current_ip.reset(ip_token)


class NoIndexMiddleware:
    """
    מונע ממנועי חיפוש לאנדקס את המערכת.

    המערכת יושבת על כתובת ציבורית (המדריכים חייבים להגיע אליה מהשטח),
    אבל היא לא אמורה להופיע בשום תוצאת חיפוש. הכותרת הזאת מורה לגוגל
    ולדומיו לא לאנדקס ולא לעקוב אחרי קישורים — בכל עמוד, בלי יוצא מן הכלל.
    """

    HEADER = "noindex, nofollow, noarchive, nosnippet, noimageindex"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response["X-Robots-Tag"] = self.HEADER
        return response


def robots_txt(request):
    """אוסר על כל סורק לגשת לכל כתובת במערכת."""
    return HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")


def ping(request):
    """
    תשובה ריקה וזולה, בלי גישה למסד הנתונים.

    בשכבת האירוח החינמית השרת נכבה אחרי כרבע שעה בלי בקשות. כל עוד
    טופס פתוח במסך, הדפדפן פונה לכאן מדי כמה דקות כדי שהשרת לא ייכבה
    באמצע עבודה ושמירה לא תיכשל.
    """
    response = HttpResponse(status=204)
    response["Cache-Control"] = "no-store"
    return response
