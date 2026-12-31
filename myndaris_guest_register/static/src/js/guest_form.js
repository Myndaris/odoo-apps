/** @odoo-module ignore **/
// Small enhancements of the guest form. The page has its own light bundle, without the scripts of the
// website, and everything except the signature also works without JavaScript.
(function () {
    "use strict";

    /** Show only the fields that the traveller needs. */
    function setUpTravellerForm(form) {
        const documentType = form.querySelector("[name=document_type]");
        const birthDate = form.querySelector("[name=birth_date]");
        const checkin = new Date(form.dataset.checkin + "T00:00:00");

        function getAge() {
            const birth = new Date(birthDate.value + "T00:00:00");
            if (!birthDate.value || Number.isNaN(birth.getTime()) || birth.getFullYear() < 1900) {
                return null;
            }
            let age = checkin.getFullYear() - birth.getFullYear();
            const month = checkin.getMonth() - birth.getMonth();
            if (month < 0 || (month === 0 && checkin.getDate() < birth.getDate())) {
                age--;
            }
            return age;
        }

        function toggle(name, isVisible) {
            for (const block of form.querySelectorAll(`[data-guest-block="${name}"]`)) {
                block.classList.toggle("d-none", !isVisible);
            }
        }

        function update() {
            const type = documentType.value;
            const age = getAge();
            toggle("number", type !== "none");
            toggle("support", type === "dni" || type === "tie");
            toggle("support-dni", type === "dni");
            toggle("support-tie", type === "tie");
            toggle("minor", age !== null && age < 18);
            toggle("no-document", type === "none");
        }

        for (const field of [documentType, birthDate]) {
            field.addEventListener("change", update);
            field.addEventListener("input", update);
        }
        update();
        const invalid = form.querySelector(".is-invalid");
        if (invalid) {
            invalid.focus();
        }
    }

    /** Draw the signature with a finger, a pen or the mouse. */
    function setUpSignature(form) {
        const canvas = form.querySelector("canvas");
        const input = form.querySelector("[name=signature]");
        const submit = form.querySelector("[type=submit]");
        const context = canvas.getContext("2d");
        let strokes = [];
        let isDrawing = false;

        function draw() {
            const ratio = Math.min(window.devicePixelRatio || 1, 2);
            const { width, height } = canvas.getBoundingClientRect();
            canvas.width = Math.round(width * ratio);
            canvas.height = Math.round(height * ratio);
            context.scale(ratio, ratio);
            context.lineWidth = 2.5;
            context.lineCap = "round";
            context.lineJoin = "round";
            context.strokeStyle = "#101828";
            for (const points of strokes) {
                context.beginPath();
                context.moveTo(points[0].x, points[0].y);
                for (let i = 1; i < points.length; i++) {
                    const middle = {
                        x: (points[i - 1].x + points[i].x) / 2,
                        y: (points[i - 1].y + points[i].y) / 2,
                    };
                    context.quadraticCurveTo(points[i - 1].x, points[i - 1].y, middle.x, middle.y);
                }
                const last = points[points.length - 1];
                context.lineTo(last.x, last.y + (points.length === 1 ? 0.1 : 0));
                context.stroke();
            }
            canvas.classList.toggle("is-empty", !strokes.length);
            submit.disabled = !strokes.length;
        }

        function getPoint(ev) {
            const box = canvas.getBoundingClientRect();
            return { x: ev.clientX - box.left, y: ev.clientY - box.top };
        }

        canvas.addEventListener("pointerdown", (ev) => {
            ev.preventDefault();
            canvas.setPointerCapture(ev.pointerId);
            isDrawing = true;
            strokes.push([getPoint(ev)]);
            draw();
        });
        canvas.addEventListener("pointermove", (ev) => {
            if (isDrawing) {
                strokes[strokes.length - 1].push(getPoint(ev));
                draw();
            }
        });
        for (const name of ["pointerup", "pointercancel"]) {
            canvas.addEventListener(name, () => {
                isDrawing = false;
            });
        }
        form.querySelector("[data-guest-clear]").addEventListener("click", () => {
            strokes = [];
            draw();
        });
        form.addEventListener("submit", () => {
            input.value = canvas.toDataURL("image/png");
        });
        window.addEventListener("resize", draw);
        draw();
    }

    function start() {
        for (const form of document.querySelectorAll("form[data-guest-form=traveller]")) {
            setUpTravellerForm(form);
        }
        for (const form of document.querySelectorAll("form[data-guest-form=signature]")) {
            setUpSignature(form);
        }
        // Avoid sending the same form twice with a double tap.
        for (const form of document.querySelectorAll("form")) {
            form.addEventListener("submit", (ev) => {
                if (form.dataset.sent) {
                    ev.preventDefault();
                }
                form.dataset.sent = "1";
            });
        }
        window.addEventListener("pageshow", () => {
            for (const form of document.querySelectorAll("form[data-sent]")) {
                delete form.dataset.sent;
            }
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", start);
    } else {
        start();
    }
})();
