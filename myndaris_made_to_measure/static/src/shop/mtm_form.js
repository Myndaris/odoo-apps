import { localization } from "@web/core/l10n/localization";
import { parseMtmMeasure } from "../core/mtm_numbers";

/**
 * Form with the measures on the page of a product.
 *
 * @param {HTMLElement} product
 * @returns {HTMLElement|null}
 */
export function getMtmForm(product) {
    return product?.querySelector(".o_mtm_form") || null;
}

function getInputs(form) {
    return [...form.querySelectorAll(".o_mtm_measure")];
}

function getExtras(form) {
    return [...form.querySelectorAll(".o_mtm_extra:checked")].map((input) => parseInt(input.value));
}

function readMeasure({ value, dataset: { min, max } }) {
    return parseMtmMeasure(value, localization.thousandsSep, parseFloat(min), parseFloat(max)) || 0;
}

/** What the visitor has chosen, as text, to know if it is the same that the server has refused. */
function getChoice(form) {
    return JSON.stringify([getInputs(form).map(readMeasure), getExtras(form)]);
}

/**
 * Measures, extras and reference to send to the server, which checks them and calculates the price.
 */
export function readMtmForm(product) {
    const form = getMtmForm(product);
    if (!form) {
        return {};
    }
    const mtm = {
        template: parseInt(form.dataset.templateId),
        extras: getExtras(form),
        reference: form.querySelector(".o_mtm_reference").value.trim(),
    };
    for (const input of getInputs(form)) {
        mtm[input.dataset.name] = readMeasure(input);
    }
    return { mtm };
}

/**
 * Show what is wrong next to each measure.
 *
 * @param {HTMLElement} form
 * @param {boolean} [checkEmpty] - whether the measures without a value are wrong too
 * @returns {HTMLElement[]} the inputs that have to be corrected
 */
export function checkMtmForm(form, checkEmpty = false) {
    return getInputs(form).filter((input) => {
        const value = readMeasure(input);
        let error = "";
        if (!input.value.trim()) {
            error = checkEmpty ? form.dataset.missingError : "";
        } else if (!value || value < parseFloat(input.dataset.min) || value > parseFloat(input.dataset.max)) {
            error = input.dataset.rangeError;
        }
        form.querySelector(`#${input.id}_error`).textContent = error;
        input.classList.toggle("is-invalid", Boolean(error));
        input.setAttribute("aria-invalid", error ? "true" : "false");
        return error;
    });
}

/**
 * Check the form before adding the product to the cart, and take the visitor to what has to be corrected.
 *
 * @returns {boolean} whether the product can be added
 */
export function canAddMtm(product) {
    const form = getMtmForm(product);
    if (!form) {
        return true;
    }
    const [wrongInput] = checkMtmForm(form, true);
    if (!wrongInput && form.dataset.refused !== getChoice(form)) {
        return true;
    }
    (wrongInput || form.querySelector(".o_mtm_status")).focus();
    return false;
}

/**
 * Show the answer of the server: the measures of the price and what each extra costs in this size.
 */
export function showMtmResult(product, result) {
    const form = getMtmForm(product);
    if (!form || !result) {
        return;
    }
    const { errors, status, extras } = result;
    const isPriced = !Object.keys(errors).length;
    product.classList.toggle("o_mtm_priced", isPriced);
    const message = errors.width || errors.height ? "" : errors.size || errors.extras;
    form.dataset.refused = message ? getChoice(form) : "";
    const statusEl = form.querySelector(".o_mtm_status");
    statusEl.textContent = isPriced ? status : message || form.dataset.startText;
    statusEl.classList.toggle("text-danger", Boolean(message));
    for (const price of form.querySelectorAll(".o_mtm_extra_price")) {
        price.textContent = extras[price.dataset.extraId] || "";
    }
}
