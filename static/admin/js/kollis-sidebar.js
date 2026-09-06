/**
 * תפריט צד מתקפל.
 *
 * ממשק הניהול מציג את כל הקבוצות כרשימה אחת ארוכה. כאן כל קבוצה הופכת
 * לכותרת שנפתחת ונסגרת בלחיצה, והמצב נשמר בדפדפן כדי שלא יתאפס בכל מעבר.
 *
 * ברירת המחדל: הכל סגור, חוץ מהקבוצה שבה נמצא המסך הנוכחי.
 */
(function () {
    "use strict";

    var STORAGE_KEY = "kollis-sidebar-open";

    function readOpenGroups() {
        try {
            var raw = window.localStorage.getItem(STORAGE_KEY);
            return raw ? JSON.parse(raw) : null;
        } catch (error) {
            return null;
        }
    }

    function writeOpenGroups(names) {
        try {
            window.localStorage.setItem(STORAGE_KEY, JSON.stringify(names));
        } catch (error) {
            /* דפדפן שחוסם אחסון — התפריט פשוט לא יזכור, וזה בסדר */
        }
    }

    function groupName(module) {
        var match = (module.className || "").match(/app-([\w-]+)/);
        return match ? match[1] : null;
    }

    function setUp() {
        var sidebar = document.getElementById("nav-sidebar");
        if (!sidebar) {
            return;
        }

        var modules = Array.prototype.slice.call(
            sidebar.querySelectorAll(".module")
        );
        if (modules.length < 2) {
            return;   // קבוצה אחת בלבד — אין מה לקפל
        }

        var stored = readOpenGroups();
        var open = [];

        modules.forEach(function (module) {
            var name = groupName(module);
            var hasCurrent = module.querySelector("tr.current-model") !== null;
            var shouldOpen = stored === null
                ? hasCurrent
                : stored.indexOf(name) !== -1 || hasCurrent;

            if (shouldOpen) {
                open.push(name);
            } else {
                module.classList.add("kollis-collapsed");
            }

            var caption = module.querySelector("caption");
            if (!caption) {
                return;
            }

            caption.setAttribute("role", "button");
            caption.setAttribute("tabindex", "0");
            caption.setAttribute("aria-expanded", shouldOpen ? "true" : "false");

            function toggle() {
                var collapsed = module.classList.toggle("kollis-collapsed");
                caption.setAttribute("aria-expanded", collapsed ? "false" : "true");

                var index = open.indexOf(name);
                if (collapsed && index !== -1) {
                    open.splice(index, 1);
                } else if (!collapsed && index === -1) {
                    open.push(name);
                }
                writeOpenGroups(open);
            }

            caption.addEventListener("click", function (event) {
                event.preventDefault();
                toggle();
            });

            caption.addEventListener("keydown", function (event) {
                if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    toggle();
                }
            });
        });

        if (stored === null) {
            writeOpenGroups(open);
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", setUp);
    } else {
        setUp();
    }
})();
