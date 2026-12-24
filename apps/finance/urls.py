from django.urls import path

from . import views

app_name = "finance"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("pdf/", views.dashboard_pdf, name="dashboard_pdf"),
    path("category/<int:category_id>/", views.category_detail, name="category"),
    path("unclassified/", views.unclassified_detail, name="unclassified"),
]
