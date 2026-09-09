/**
 * הגנה על עבודה שלא נשמרה.
 *
 * בשכבה החינמית של האירוח השרת נכבה אחרי כרבע שעה בלי בקשות. מי
 * שכותב סיכום ארוך ולוחץ שמירה אחרי הפסקה עלול לגלות שהשרת מתעורר
 * והטופס אבד. שלוש שכבות מטפלות בזה:
 *
 *   1. דופק — בקשה קטנה כל כמה דקות כל עוד טופס פתוח, כדי שהשרת
 *      פשוט לא ייכבה תוך כדי עבודה. זו המניעה עצמה.
 *   2. טיוטה מקומית — מה שמוקלד נשמר בדפדפן. אם השמירה נכשלה,
 *      בפתיחה הבאה מוצעת שחזור.
 *   3. אזהרה ביציאה — מי שסוגר עם שינויים שלא נשמרו מקבל שאלה.
 *
 * הטיוטה נשמרת רק בדפדפן של המשתמש ואינה נשלחת לשום מקום. שדות
 * סיסמה, קבצים ואסימוני אבטחה אינם נשמרים כלל.
 */
(function () {
    "use strict";

    var PING_URL = "/ping/";
    var PING_EVERY = 9 * 60 * 1000;      // פחות מרבע שעה, שהשרת לא יספיק להירדם
    var PING_STOP_AFTER = 3 * 60 * 60 * 1000;
    var SAVE_DEBOUNCE = 800;
    var STORAGE_PREFIX = "kollis-draft:";

    function isLoginScreen() {
        // מסך הכניסה אינו עבודה שצריך להציל, ואין לשמור ממנו דבר —
        // גם לא את שם המשתמש.
        return document.body.classList.contains("login") ||
               !!document.getElementById("login-form");
    }

    function adminForm() {
        if (isLoginScreen()) return null;
        // טופס ציבורי (מילוי משוב על ידי מדריך) מסמן את עצמו
        var marked = document.querySelector("form[data-rescue]");
        if (marked) return marked;
        var candidates = document.querySelectorAll("#content-main form");
        for (var i = 0; i < candidates.length; i++) {
            if (candidates[i].querySelector(".submit-row")) {
                return candidates[i];
            }
        }
        return null;
    }

    // ---------------------------------------------------------- דופק

    function startHeartbeat() {
        var startedAt = Date.now();
        var timer = window.setInterval(function () {
            if (Date.now() - startedAt > PING_STOP_AFTER) {
                window.clearInterval(timer);
                return;
            }
            if (document.hidden) {
                return;      // אין טעם להחזיק שרת ער בשביל לשונית שלא נוגעים בה
            }
            fetch(PING_URL, { method: "GET", cache: "no-store" }).catch(function () {
                /* אין דבר לעשות; הניסיון הבא ינסה שוב */
            });
        }, PING_EVERY);
    }

    // ---------------------------------------------------------- טיוטה

    function skipField(field) {
        if (!field.name) return true;
        if (field.name === "csrfmiddlewaretoken") return true;
        if (field.disabled) return true;
        var type = (field.type || "").toLowerCase();
        return type === "password" || type === "file" || type === "hidden";
    }

    function snapshot(form) {
        var data = {};
        var fields = form.querySelectorAll("input, textarea, select");
        for (var i = 0; i < fields.length; i++) {
            var field = fields[i];
            if (skipField(field)) continue;
            var type = (field.type || "").toLowerCase();
            if (type === "checkbox" || type === "radio") {
                data[field.name + "::" + field.value] = field.checked;
            } else if (field.multiple) {
                data[field.name] = Array.prototype.slice
                    .call(field.selectedOptions)
                    .map(function (option) { return option.value; });
            } else {
                data[field.name] = field.value;
            }
        }
        return data;
    }

    function applySnapshot(form, data) {
        var fields = form.querySelectorAll("input, textarea, select");
        for (var i = 0; i < fields.length; i++) {
            var field = fields[i];
            if (skipField(field)) continue;
            var type = (field.type || "").toLowerCase();
            if (type === "checkbox" || type === "radio") {
                var key = field.name + "::" + field.value;
                if (key in data) field.checked = data[key];
            } else if (field.multiple) {
                var chosen = data[field.name];
                if (Array.isArray(chosen)) {
                    for (var j = 0; j < field.options.length; j++) {
                        field.options[j].selected = chosen.indexOf(field.options[j].value) !== -1;
                    }
                }
            } else if (field.name in data) {
                field.value = data[field.name];
            }
        }
    }

    function sameSnapshot(a, b) {
        try {
            return JSON.stringify(a) === JSON.stringify(b);
        } catch (error) {
            return true;
        }
    }

    function storageKey() {
        return STORAGE_PREFIX + window.location.pathname;
    }

    function readDraft() {
        try {
            var raw = window.localStorage.getItem(storageKey());
            return raw ? JSON.parse(raw) : null;
        } catch (error) {
            return null;
        }
    }

    function writeDraft(payload) {
        try {
            window.localStorage.setItem(storageKey(), JSON.stringify(payload));
        } catch (error) {
            /* דפדפן שחוסם אחסון — פשוט אין רשת ביטחון */
        }
    }

    function clearDraft() {
        try {
            window.localStorage.removeItem(storageKey());
        } catch (error) { /* לא קריטי */ }
    }

    function whenText(timestamp) {
        var minutes = Math.round((Date.now() - timestamp) / 60000);
        if (minutes < 1) return "לפני פחות מדקה";
        if (minutes < 60) return "לפני " + minutes + " דקות";
        var hours = Math.round(minutes / 60);
        return "לפני " + hours + " שעות";
    }

    function offerRestore(form, draft, baseline) {
        var bar = document.createElement("div");
        bar.className = "kollis-draft";

        var text = document.createElement("span");
        text.style.flex = "1";
        text.textContent =
            "נמצאה טיוטה מ" + whenText(draft.at) + " שלא נשמרה. לשחזר אותה?";

        var restore = document.createElement("button");
        restore.type = "button";
        restore.className = "primary";
        restore.textContent = "שחזור הטיוטה";

        var discard = document.createElement("button");
        discard.type = "button";
        discard.textContent = "התעלמות";

        restore.addEventListener("click", function () {
            applySnapshot(form, draft.data);
            bar.remove();
        });
        discard.addEventListener("click", function () {
            clearDraft();
            bar.remove();
        });

        bar.appendChild(text);
        bar.appendChild(restore);
        bar.appendChild(discard);
        form.insertBefore(bar, form.firstChild);
    }

    // ---------------------------------------------------------- הפעלה

    function setUp() {
        var form = adminForm();
        if (!form) return;

        startHeartbeat();

        var baseline = snapshot(form);
        var draft = readDraft();
        if (draft && draft.data && !sameSnapshot(draft.data, baseline)) {
            offerRestore(form, draft, baseline);
        } else if (draft) {
            clearDraft();       // הטיוטה זהה למה שכבר שמור בשרת
        }

        var timer = null;
        var dirty = false;

        form.addEventListener("input", function () {
            dirty = true;
            window.clearTimeout(timer);
            timer = window.setTimeout(function () {
                writeDraft({ at: Date.now(), data: snapshot(form) });
            }, SAVE_DEBOUNCE);
        });
        form.addEventListener("change", function () { dirty = true; });

        form.addEventListener("submit", function () {
            dirty = false;
            window.clearTimeout(timer);
            // הטיוטה נשארת עד לטעינה הבאה: אם השמירה תיכשל היא עדיין כאן
            writeDraft({ at: Date.now(), data: snapshot(form) });
        });

        window.addEventListener("beforeunload", function (event) {
            if (!dirty) return;
            event.preventDefault();
            event.returnValue = "";
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", setUp);
    } else {
        setUp();
    }
})();
