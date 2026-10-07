/**
 * מילוי הנוסח ברגע בחירת הקריטריון.
 *
 * בבניית משוב בוחרים קריטריון מהמאגר, והכותרת והפירוט שלו נכתבים מיד
 * לשדות שלידו — בלי לחכות לשמירה ובלי להקליד. משם הנוסח פתוח לעריכה,
 * כי אותו קריטריון מנוסח קצת אחרת בין הדרכה להדרכה.
 *
 * מה שהוקלד ביד לא נדרס: שינוי הקריטריון מחליף את הנוסח רק אם מה
 * שכתוב בשדה הוא בדיוק נוסח מהמאגר, כלומר אף אחד לא נגע בו.
 */
(function () {
    "use strict";

    var source = document.getElementById("kollis-criteria");
    if (!source) return;

    var TEXTS;
    try {
        TEXTS = JSON.parse(source.textContent);
    } catch (error) {
        return;      // בלי הנתונים פשוט אין מילוי אוטומטי
    }

    // כל נוסח שמגיע מהמאגר — זה שמותר לדרוס
    var untouched = {"": true};
    Object.keys(TEXTS).forEach(function (key) {
        untouched[TEXTS[key].title] = true;
        untouched[TEXTS[key].description] = true;
    });

    function rowOf(element) {
        return element.closest("tr") || element.closest(".inline-related");
    }

    function fillFrom(select) {
        var row = rowOf(select);
        if (!row) return;

        var data = TEXTS[select.value];
        if (!data) return;

        var pairs = [
            [row.querySelector('[name$="-title_snapshot"]'), data.title],
            [row.querySelector('[name$="-description_snapshot"]'), data.description],
        ];

        pairs.forEach(function (pair) {
            var field = pair[0];
            if (!field) return;
            var current = (field.value || "").trim();
            if (untouched[current]) {
                field.value = pair[1] || "";
            }
        });
    }

    function isCriterionSelect(element) {
        return element && element.name && /-criterion$/.test(element.name);
    }

    // ה-select של הקריטריון עטוף ב-select2, שמשדר את האירוע דרך jQuery
    // של מסכי הניהול. האזנה עליו תופסת גם שורות שנוספו אחרי הטעינה.
    var jq = window.django && window.django.jQuery;
    if (jq) {
        jq(document).on("change", "select", function () {
            if (isCriterionSelect(this)) fillFrom(this);
        });
    } else {
        document.addEventListener("change", function (event) {
            if (isCriterionSelect(event.target)) fillFrom(event.target);
        });
    }
})();
