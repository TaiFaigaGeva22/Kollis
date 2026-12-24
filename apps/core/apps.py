from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    label = "core"
    verbose_name = "מערכת והרשאות"

    def ready(self):
        """
        מחליף את סידור דף הבית ותפריט הצד.

        נעשה כאן ולא בזמן הייבוא, כדי שכל האפליקציות כבר יהיו רשומות
        ברגע שהרשימה נבנית.
        """
        from . import navigation

        navigation.install()
