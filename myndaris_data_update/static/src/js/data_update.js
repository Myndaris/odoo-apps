/** @odoo-module **/

// Offer the states of the chosen country. Without JavaScript, the form only offers those of the
// country that was already chosen.
async function updateStates(country) {
    const select = country.form.elements[country.dataset.myndarisCountry];
    const states = [];
    if (country.value) {
        const response = await fetch(`/data-update/states/${encodeURIComponent(country.value)}`);
        if (response.ok) {
            states.push(...(await response.json()));
        }
    }
    select.replaceChildren(
        new Option("", ""),
        ...states.map(([id, name]) => new Option(name, id))
    );
}

document.addEventListener("change", (ev) => {
    if (ev.target.matches?.(".o_myndaris_data_form select[data-myndaris-country]")) {
        updateStates(ev.target);
    }
});

function focusFirstError() {
    document.querySelector(".o_myndaris_data_form .is-invalid")?.focus();
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", focusFirstError);
} else {
    focusFirstError();
}
