from django.urls import path

from . import views

app_name = "feedback"

urlpatterns = [
    path("<str:token>/", views.overview, name="overview"),
    path("<str:token>/t/<int:enrollment_id>/", views.fill, name="fill"),
    path("<str:token>/new/", views.new_trainee, name="new_trainee"),
    path("<str:token>/t/<int:enrollment_id>/remove/", views.remove_trainee, name="remove_trainee"),
    path("<str:token>/submit/", views.submit_all, name="submit_all"),
    path("<str:token>/done/", views.done, name="done"),
]
