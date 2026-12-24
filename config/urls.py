from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from apps.core.middleware import ping, robots_txt

urlpatterns = [
    path("admin/", admin.site.urls),

    # המערכת לא אמורה להופיע בשום מנוע חיפוש.
    path("robots.txt", robots_txt),

    # שומר על השרת ער כל עוד טופס פתוח במסך.
    path("ping/", ping),

    # טופס מילוי המשוב של המדריך — קישור אישי, בלי חשבון ובלי סיסמה.
    path("f/", include("apps.feedback.urls")),

    # מבחן מסכם. קישור אחד עובר בקבוצה, וכל חניך מזדהה בשמו.
    path("e/", include("apps.exams.urls")),

    # מסמכים להפצה (משוב, סיכום) — למורשי המערכת בלבד.
    path("docs/", include("apps.core.urls")),

    # הדשבורד הפיננסי — למי שסומן במפורש בלבד, גם לא למנהל-על.
    path("finance/", include("apps.finance.urls")),

    path("", RedirectView.as_view(url="/admin/", permanent=False)),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
