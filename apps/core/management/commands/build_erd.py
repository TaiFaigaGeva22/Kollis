"""
מייצר את תרשים מודל הנתונים כקובץ draw.io.

התרשים נגזר מהמודלים עצמם ולא מצויר ביד, ולכן אפשר לייצר אותו מחדש
אחרי כל שינוי במבנה. הפקודה נכשלת אם שדה שמופיע בתרשים אינו קיים
במודל — תרשים שלא תואם לקוד מטעה יותר מאשר אין תרשים.

הרצה:  python manage.py build_erd
"""

import html
from pathlib import Path

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError

OUTPUT = Path("docs/erd.drawio")


W, ROW, HEAD, GAP_X, GAP_Y = 230, 22, 32, 90, 40

# (מזהה, כותרת, תת-כותרת בעברית, שדות)
ENTITIES = {
    "Client":      ("לקוח", ["name", "contact_name", "phone", "email",
                             "requires_nda", "country"]),
    "Project":     ("פרויקט", ["client ↗", "name", "training_type ↗", "location", "status"]),
    "Course":      ("שם אימון מהמאגר", ["name", "is_active", "order"]),
    "Training":    ("מופע אימון", ["project ↗", "course ↗", "start_date", "end_date",
                                    "expected_trainees", "vehicles ⇄"]),
    "Trainee":     ("חניך", ["full_name", "organization", "country", "gender"]),
    "Enrollment":  ("השתתפות באימון", ["training ↗", "trainee ↗", "serial", "exam_score"]),
    "Criterion":   ("קריטריון במאגר", ["title", "description", "category",
                                        "training_types ⇄", "is_active"]),
    "FeedbackForm": ("תבנית משוב", ["training ↗", "title", "status",
                                     "include_exam_score", "instructor_adds_trainees"]),
    "FeedbackFormCriterion": ("קריטריון בתבנית", ["form ↗", "criterion ↗",
                                                   "title_snapshot", "description_snapshot",
                                                   "order"]),
    "Instructor":  ("מדריך", ["full_name", "phone", "employment_type",
                              "day_rate", "languages", "is_active"]),
    "FeedbackAssignment": ("קישור אישי למדריך", ["form ↗", "instructor ↗", "token",
                                                  "slots", "sent_at", "opened_at",
                                                  "expires_at"]),
    "FeedbackResponse": ("משוב על חניך", ["assignment ↗", "enrollment ↗", "status",
                                           "exam_score", "submitted_at", "approved_at"]),
    "FeedbackRating": ("דירוג קריטריון", ["response ↗", "form_criterion ↗",
                                           "score 1-5", "comment"]),
    "FeedbackNote": ("דגש", ["response ↗", "note_type", "text", "order"]),
    "TrainingSummary": ("סיכום אימון", ["training ↗", "status", "lessons",
                                         "trainee_summary", "instructor_summary",
                                         "include_criteria_averages"]),

    # --- מבחנים ---
    "Question":     ("שאלה במאגר", ["text", "category", "is_active", "order"]),
    "QuestionOption": ("אפשרות במאגר", ["question ↗", "text", "is_correct", "order"]),
    "Exam":         ("מבחן", ["training ↗", "title", "pass_mark", "status"]),
    "ExamQuestion": ("שאלה במבחן", ["exam ↗", "question ↗", "text_snapshot", "order"]),
    "ExamOption":   ("אפשרות במבחן", ["item ↗", "text_snapshot", "is_correct", "order"]),
    "ExamLink":     ("קישור לקבוצה", ["exam ↗", "token", "sent_at", "expires_at",
                                        "is_revoked"]),
    "ExamAttempt":  ("מענה של חניך", ["link ↗", "trainee ↗", "full_name", "token",
                                       "submitted_at", "score"]),
    "ExamAnswer":   ("תשובה", ["attempt ↗", "item ↗", "chosen ↗"]),

    # --- כספים ---
    "Category":     ("קטגוריה בדוח", ["name", "kind", "parent ↗", "order", "is_active"]),
    "SourceFile":   ("קובץ שנטען", ["kind", "upload", "original_name", "content_hash",
                                     "period_start", "period_end", "status", "rows_read"]),
    "Transaction":  ("תנועה", ["source_file ↗", "source_row", "occurred_on", "merchant",
                                "direction", "amount", "currency", "amount_ils",
                                "rate_used", "category ↗", "issuer_sector",
                                "is_confirmed", "is_excluded"]),
    "Invoice":      ("חשבונית", ["document", "number", "client_name", "issued_on",
                                  "amount_before_vat", "vat_amount", "amount_total",
                                  "is_paid", "paid_on", "transaction ↗"]),
    "ClassificationRule": ("כלל סיווג שנלמד", ["pattern", "category ↗", "hits",
                                                 "is_active"]),
    "ExchangeRate": ("שער מטבע", ["currency", "rate_date", "rate", "fetched_from"]),
}

# עמודה, שורה בתוך העמודה
PLACES = {
    "Client": (0, 0), "Project": (0, 1), "Course": (0, 2),
    "Training": (1, 0), "Trainee": (1, 1), "Enrollment": (1, 2), "TrainingSummary": (1, 3),
    "FeedbackForm": (2, 0), "Criterion": (2, 1), "FeedbackFormCriterion": (2, 2),
    "Instructor": (2, 3),
    "FeedbackAssignment": (3, 0), "FeedbackResponse": (3, 1),
    "FeedbackRating": (3, 2), "FeedbackNote": (3, 3),

    "Question": (4, 0), "QuestionOption": (4, 1), "Exam": (4, 2),
    "ExamQuestion": (4, 3), "ExamOption": (4, 4),
    "ExamLink": (5, 0), "ExamAttempt": (5, 1), "ExamAnswer": (5, 2),

    "SourceFile": (6, 0), "Transaction": (6, 1), "Invoice": (6, 2),
    "Category": (7, 0), "ClassificationRule": (7, 1), "ExchangeRate": (7, 2),
}

# (מקור, יעד, תווית)
EDGES = [
    ("Client", "Project", "פרויקטים"),
    ("Project", "Training", "מופעים"),
    ("Course", "Training", "שם האימון"),
    ("Training", "Enrollment", "חניכים"),
    ("Trainee", "Enrollment", "השתתפויות"),
    ("Training", "TrainingSummary", "סיכום"),
    ("Training", "FeedbackForm", "תבנית"),
    ("FeedbackForm", "FeedbackFormCriterion", "קריטריונים"),
    ("Criterion", "FeedbackFormCriterion", "נוסח מוקפא"),
    ("FeedbackForm", "FeedbackAssignment", "קישור לכל מדריך"),
    ("Instructor", "FeedbackAssignment", "מדריכים"),
    ("FeedbackAssignment", "FeedbackResponse", "מילוי"),
    ("Enrollment", "FeedbackResponse", "לכל חניך"),
    ("FeedbackResponse", "FeedbackRating", "דירוגים"),
    ("FeedbackResponse", "FeedbackNote", "דגשים"),

    ("Question", "QuestionOption", "אפשרויות"),
    ("Training", "Exam", "מבחן"),
    ("Exam", "ExamQuestion", "שאלות"),
    ("Question", "ExamQuestion", "נוסח מוקפא"),
    ("ExamQuestion", "ExamOption", "אפשרויות"),
    ("Exam", "ExamLink", "קישור"),
    ("ExamLink", "ExamAttempt", "מענים"),
    ("Trainee", "ExamAttempt", "נבחן"),
    ("ExamAttempt", "ExamAnswer", "תשובות"),

    ("SourceFile", "Transaction", "שורות"),
    ("Category", "Transaction", "סיווג"),
    ("Category", "Category", "תת-קטגוריה"),
    ("Category", "ClassificationRule", "נלמד"),
    ("Invoice", "Transaction", "זכות מקבילה"),
]

COLOURS = {
    0: ("#E6F1FB", "#185FA5"),   # לקוחות ופרויקטים
    1: ("#E1F5EE", "#0F6E56"),   # אימונים וחניכים
    2: ("#EEEDFE", "#534AB7"),   # תבנית המשוב
    3: ("#FAEEDA", "#854F0B"),   # המילוי בפועל
    4: ("#FDECEF", "#9B2242"),   # מאגר השאלות והמבחן
    5: ("#FBE8F3", "#8C2F6B"),   # המענה של החניך
    6: ("#E8F3E6", "#2E6B22"),   # הקבצים והתנועות
    7: ("#EFEFEA", "#5A5A4A"),   # ההגדרות שמאחורי הסיווג
}


def box_height(fields):
    return HEAD + ROW * len(fields) + 8


def build():
    # גובה כל עמודה נצבר בנפרד, כדי שלא יהיו חפיפות
    y_cursor = {c: 40 for c in range(len(COLOURS))}
    placed = {}
    for name, (col, row) in sorted(PLACES.items(), key=lambda kv: (kv[1][0], kv[1][1])):
        fields = ENTITIES[name][1]
        h = box_height(fields)
        x = 40 + col * (W + GAP_X)
        y = y_cursor[col]
        placed[name] = (x, y, h, col)
        y_cursor[col] = y + h + GAP_Y

    cells = []
    for name, (x, y, h, col) in placed.items():
        hebrew, fields = ENTITIES[name]
        fill, stroke = COLOURS[col]
        title = html.escape(f"{name}  ·  {hebrew}")
        style = (f"swimlane;html=1;startSize={HEAD};fontSize=13;fontStyle=1;"
                 f"fillColor={fill};strokeColor={stroke};fontColor=#1A231D;"
                 f"rounded=1;arcSize=6;swimlaneFillColor=#FFFFFF;"
                 f"verticalAlign=middle;align=center;")
        cells.append(
            f'        <mxCell id="{name}" value="{title}" style="{style}" vertex="1" parent="1">\n'
            f'          <mxGeometry x="{x}" y="{y}" width="{W}" height="{h}" as="geometry" />\n'
            f'        </mxCell>'
        )
        body = html.escape("\n".join(fields)).replace("\n", "&#10;")
        fstyle = ("text;html=1;align=left;verticalAlign=top;spacingLeft=10;spacingTop=4;"
                  "fontSize=12;fontColor=#4A544D;strokeColor=none;fillColor=none;")
        cells.append(
            f'        <mxCell id="{name}_f" value="{body}" style="{fstyle}" vertex="1" parent="{name}">\n'
            f'          <mxGeometry y="{HEAD}" width="{W}" height="{h - HEAD}" as="geometry" />\n'
            f'        </mxCell>'
        )

    for number, (src, dst, label) in enumerate(EDGES, start=1):
        style = ("edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;"
                 "startArrow=ERone;startFill=0;endArrow=ERoneToMany;endFill=0;"
                 "strokeColor=#69727D;fontSize=11;fontColor=#4A544D;")
        cells.append(
            f'        <mxCell id="e{number}" value="{html.escape(label)}" style="{style}" '
            f'edge="1" parent="1" source="{src}" target="{dst}">\n'
            f'          <mxGeometry relative="1" as="geometry" />\n'
            f'        </mxCell>'
        )

    body = "\n".join(cells)
    return f'''<mxfile host="app.diagrams.net" type="device">
  <diagram name="מודל הנתונים — מערכת קוליס" id="kollis-erd">
    <mxGraphModel dx="1400" dy="900" grid="1" gridSize="10" guides="1" tooltips="1"
                  connect="1" arrows="1" fold="1" page="1" pageScale="1"
                  pageWidth="1600" pageHeight="1200" math="0" shadow="0">
      <root>
        <mxCell id="0" />
        <mxCell id="1" parent="0" />
{body}
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
'''




class Command(BaseCommand):
    help = "מייצר את docs/erd.drawio מתוך המודלים"

    def handle(self, *args, **options):
        self._verify()
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(build(), encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(
            f"נוצר {OUTPUT} - {len(ENTITIES)} טבלאות, {len(EDGES)} קשרים"
        ))

    def _verify(self):
        """כל שם טבלה וכל שם שדה חייבים להתקיים במודלים."""
        by_name = {model.__name__: model for model in apps.get_models()}
        problems = []

        for name, (_, fields) in ENTITIES.items():
            model = by_name.get(name)
            if model is None:
                problems.append(f"אין מודל בשם {name}")
                continue
            real = {f.name for f in model._meta.get_fields()}
            for field in fields:
                base = field.split(" ")[0]
                if base not in real:
                    problems.append(f"{name}.{base} אינו קיים במודל")

        for source, target, _ in EDGES:
            for side in (source, target):
                if side not in ENTITIES:
                    problems.append(f"קשר אל {side}, שאינו בתרשים")

        if problems:
            gap = chr(10) + '  '
            raise CommandError(
                'התרשים אינו תואם למודלים:' + gap + gap.join(problems)
            )
