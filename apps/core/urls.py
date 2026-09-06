from django.urls import path

from . import views

app_name = "docs"

urlpatterns = [
    path("feedback/<int:pk>/", views.feedback_preview, name="feedback"),
    path("feedback/<int:pk>/pdf/", views.feedback_pdf, name="feedback_pdf"),
    path("summary/<int:pk>/", views.summary_preview, name="summary"),
    path("summary/<int:pk>/pdf/", views.summary_pdf, name="summary_pdf"),
    path("certificate/<int:pk>/", views.certificate_preview, name="certificate"),
    path("certificate/<int:pk>/pdf/", views.certificate_pdf, name="certificate_pdf"),
]
