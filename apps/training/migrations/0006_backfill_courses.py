"""
מעביר את שמות האימונים הקיימים למאגר השמות.

עד עכשיו השם הוקלד בכל אימון מחדש, ולכן אותו שם הופיע כמה פעמים בלי
קשר ביניהם. כאן כל שם ייחודי הופך לרשומה אחת במאגר, וכל האימונים
שנשאו אותו מקושרים אליה.
"""

from django.db import migrations


def move_names_into_catalogue(apps, schema_editor):
    Course = apps.get_model("training", "Course")
    Training = apps.get_model("training", "Training")

    for order, name in enumerate(
        sorted({t.name.strip() for t in Training.objects.all() if t.name.strip()}),
        start=1,
    ):
        course, _ = Course.objects.get_or_create(name=name, defaults={"order": order})
        Training.objects.filter(name=name, course__isnull=True).update(course=course)


def move_names_back(apps, schema_editor):
    """השם כבר שמור כטקסט על האימון, ולכן אין מה לשחזר."""
    Training = apps.get_model("training", "Training")
    Training.objects.update(course=None)


class Migration(migrations.Migration):

    dependencies = [
        ("training", "0005_alter_training_name_alter_training_start_date_course_and_more"),
    ]

    operations = [
        migrations.RunPython(move_names_into_catalogue, move_names_back),
    ]
