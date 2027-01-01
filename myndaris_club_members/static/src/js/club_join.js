/** @odoo-module **/

// Show the details of the parent or guardian as soon as the date of birth is under 18. Without
// JavaScript, the form shows them after sending it.
function updateGuardian(form) {
    const field = form.querySelector("[name='birthdate']");
    const [year, month, day] = field.value.split("-").map(Number);
    const isMinor = year > 1900 && new Date(year + 18, month - 1, day) > new Date();
    const block = form.querySelector(".o_myndaris_club_guardian");
    block.classList.toggle("d-none", !isMinor);
    for (const input of block.querySelectorAll("input")) {
        input.required = isMinor;
    }
    form.querySelector("[name='email']").required = !isMinor;
    form.querySelector(".o_myndaris_club_optional").classList.toggle("d-none", !isMinor);
}

document.addEventListener("input", (ev) => {
    if (ev.target.matches?.(".o_myndaris_club_form [name='birthdate']")) {
        updateGuardian(ev.target.form);
    }
});

function start() {
    const form = document.querySelector(".o_myndaris_club_form");
    if (form) {
        updateGuardian(form);
        form.querySelector(".is-invalid")?.focus();
    }
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
} else {
    start();
}
