"""
שומר את המשתמש המחובר בהקשר של הבקשה הנוכחית, כדי שרישום ביומן הפעולות
יוכל לדעת מי ביצע פעולה גם מקוד שלא מקבל את הבקשה ישירות.
"""

from contextvars import ContextVar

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
