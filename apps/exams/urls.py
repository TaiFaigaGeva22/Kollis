"""כתובות המבחן. הקישור הקבוצתי, והכתובת האישית של כל נבחן."""

from django.urls import path

from . import views

app_name = "exams"

urlpatterns = [
    path("<str:token>/", views.start, name="start"),
    path("<str:token>/t/<str:attempt_token>/", views.result, name="result"),
    path("<str:token>/t/<str:attempt_token>/fill/", views.fill, name="fill"),
]
