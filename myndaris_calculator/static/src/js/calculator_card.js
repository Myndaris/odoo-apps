import { post } from "@web/core/network/http_service";
import { insertThousandsSep } from "@web/core/utils/numbers";
import { evaluate, isTrue, roundHalfUp } from "./formula";

const STATUS_DELAY = 1000;
const PRINTING_CLASS = "o_myndaris_calculator_printing";

/**
 * What the visitor can do with a calculator: change the values, see the results, print them and
 * send them. It follows the same steps as the method _calculate of the server.
 */
export class CalculatorCard {
    /**
     * @param {HTMLElement} el rendered by the template calculator_card
     */
    constructor(el) {
        this.el = el;
        this.config = JSON.parse(el.dataset.config);
        this.fieldEls = new Map(
            [...el.querySelectorAll(".o_myndaris_calculator_field")].map((fieldEl) => [fieldEl.dataset.code, fieldEl])
        );
        this.contactEl = el.querySelector(".o_myndaris_calculator_contact");
        this.listeners = new AbortController();
    }

    start() {
        // The credit is shown only once per page.
        const creditEl = this.el.querySelector(".o_myndaris_calculator_credit");
        if (creditEl && document.querySelector(".o_myndaris_calculator_credit") !== creditEl) {
            creditEl.remove();
        }
        const fieldsEl = this.el.querySelector(".o_myndaris_calculator_fields");
        this.listen(fieldsEl, "input", () => this.update());
        this.listen(fieldsEl, "change", () => this.update());
        this.listen(this.el.querySelector(".o_myndaris_calculator_print"), "click", () => this.print());
        this.listen(this.el.querySelector(".o_myndaris_calculator_open_contact"), "click", (ev) =>
            this.toggleContact(ev.currentTarget)
        );
        // An error is out of date as soon as the visitor corrects it.
        this.listen(this.contactEl, "input", (ev) => this.setError(ev.target.parentElement, ""));
        this.listen(this.contactEl, "submit", (ev) => {
            ev.preventDefault();
            this.send();
        });
        // After going back in the history, browsers keep the values that the visitor wrote.
        this.update();
    }

    destroy() {
        clearTimeout(this.statusTimer);
        this.listeners.abort();
        this.sheetEl?.remove();
    }

    listen(el, event, handler) {
        el?.addEventListener(event, handler, { signal: this.listeners.signal });
    }

    // Values and results

    /**
     * @returns {string} what the visitor wrote or chose, as it is sent to the server
     */
    getInput(field) {
        const fieldEl = this.fieldEls.get(field.code);
        if (field.type === "buttons" || field.type === "checkbox") {
            return fieldEl.querySelector("input:checked")?.value || "";
        }
        return fieldEl.querySelector("input, select").value;
    }

    /**
     * @returns {number|null} null if what the visitor wrote is not valid
     */
    readNumber(field) {
        const input = this.getInput(field);
        switch (field.type) {
            case "checkbox":
                return input ? field.value : 0;
            case "buttons":
            case "list":
                return field.choices[input] ?? null;
        }
        // An empty text is the number 0 for JavaScript.
        const number = input.trim() ? Number(input) : NaN;
        return number >= field.minimum && number <= field.maximum ? number : null;
    }

    isShown(field, numbers) {
        if (field.visible_if === null) {
            return true;
        }
        try {
            return isTrue(evaluate(field.visible_if, numbers));
        } catch {
            return false;
        }
    }

    update() {
        const numbers = new Map();
        this.hasErrors = false;
        for (const field of this.config.fields) {
            const fieldEl = this.fieldEls.get(field.code);
            const isShown = this.isShown(field, numbers);
            const number = isShown ? this.readNumber(field) : 0;
            fieldEl.hidden = !isShown;
            numbers.set(field.code, number);
            this.setError(fieldEl, number === null ? field.error || this.config.texts.invalid : "");
            this.hasErrors ||= number === null;
            if (field.type === "slider") {
                fieldEl.querySelector("output").textContent = this.formatAnswer(field);
                const inputEl = fieldEl.querySelector("input");
                const part = (Number(inputEl.value) - field.minimum) / (field.maximum - field.minimum);
                inputEl.style.setProperty("--myndaris-calculator-fill", `${100 * part}%`);
            }
        }
        this.results = [];
        for (const result of this.config.results) {
            let number = null;
            try {
                number = evaluate(result.formula, numbers);
            } catch {
                // The template shows a dash too when there is no result.
            }
            numbers.set(result.code, number);
            if (result.display !== "hidden") {
                const text = number === null ? "—" : this.formatNumber(number, result.decimals, result);
                this.results.push({ label: result.label, text, isMain: result.display === "main" });
                this.el.querySelector(`[data-result="${result.code}"]`).textContent = text;
            }
        }
        this.planStatus();
    }

    /**
     * Tell the main results to screen readers when the visitor stops changing the values.
     */
    planStatus() {
        const mainResults = this.results.filter((result) => result.isMain);
        const text = (mainResults.length ? mainResults : this.results)
            .map((result) => `${result.label}: ${result.text}`)
            .join(". ");
        clearTimeout(this.statusTimer);
        if (this.status !== undefined && this.status !== text) {
            this.statusTimer = setTimeout(() => {
                this.el.querySelector(".o_myndaris_calculator_status").textContent = text;
            }, STATUS_DELAY);
        }
        this.status = text;
    }

    /**
     * Write a number as in the language of the page. It is the same as _format_number of the server.
     */
    formatNumber(number, decimals, { prefix, suffix }) {
        const { decimal_point, thousands_sep, grouping } = this.config;
        const [integers, fraction] = (roundHalfUp(number, decimals) + 0).toFixed(decimals).split(".");
        const text = insertThousandsSep(integers, thousands_sep, grouping);
        return prefix + (fraction ? text + decimal_point + fraction : text) + suffix;
    }

    formatAnswer(field) {
        const input = this.getInput(field);
        switch (field.type) {
            case "checkbox":
                return input ? this.config.texts.yes : this.config.texts.no;
            case "buttons":
                return this.fieldEls.get(field.code).querySelector("input:checked").nextElementSibling.textContent;
            case "list":
                return this.fieldEls.get(field.code).querySelector("select").selectedOptions[0].textContent;
        }
        const decimals = Math.min(4, (String(Number(input)).split(".")[1] || "").length);
        return this.formatNumber(Number(input), decimals, field);
    }

    /**
     * @param {HTMLElement} el what contains the control and the place for its error
     * @param {string} message empty if there is no error
     */
    setError(el, message) {
        const errorEl = el.querySelector(".o_myndaris_calculator_error");
        if (errorEl) {
            errorEl.textContent = message;
            errorEl.hidden = !message;
        }
        const inputEl = el.querySelector(".form-control, .form-select");
        inputEl?.classList.toggle("is-invalid", !!message);
        inputEl?.setAttribute("aria-invalid", !!message);
    }

    // Contact form

    toggleContact(buttonEl) {
        this.contactEl.hidden = !this.contactEl.hidden;
        buttonEl.setAttribute("aria-expanded", !this.contactEl.hidden);
        if (!this.contactEl.hidden) {
            this.contactEl.elements.name.focus({ preventScroll: true });
            this.contactEl.scrollIntoView({ block: "nearest", behavior: this.getScrollBehavior() });
        }
    }

    async send() {
        if (this.isSending) {
            return;
        }
        const { texts } = this.config;
        if (this.hasErrors) {
            this.focusFirstError();
            return;
        }
        const answers = {};
        for (const field of this.config.fields) {
            answers[field.code] = this.getInput(field);
        }
        const { name, email, message, website } = this.contactEl.elements;
        const submitEl = this.contactEl.querySelector(".o_myndaris_calculator_submit");
        this.isSending = true;
        submitEl.disabled = true;
        let reply;
        try {
            reply = await post("/myndaris_calculator/send", {
                csrf_token: odoo.csrf_token,
                calculator_id: this.el.dataset.calculatorId,
                answers: JSON.stringify(answers),
                name: name.value,
                email: email.value,
                message: message.value,
                website: website.value,
            });
        } catch {
            reply = { errors: { common: texts.failed } };
        }
        this.isSending = false;
        submitEl.disabled = false;
        if (reply.sent) {
            this.showThanks();
        } else {
            this.showErrors(reply.errors);
        }
    }

    showErrors({ common = "", contact = {}, fields = {} }) {
        for (const inputEl of [this.contactEl.elements.name, this.contactEl.elements.email]) {
            this.setError(inputEl.parentElement, contact[inputEl.name] || "");
        }
        for (const [code, message] of Object.entries(fields)) {
            // A field added after the visitor opened the page is not there: the common error explains it.
            const fieldEl = this.fieldEls.get(code);
            if (fieldEl) {
                this.setError(fieldEl, message);
            }
        }
        const errorEl = this.contactEl.querySelector(".o_myndaris_calculator_form_error");
        errorEl.textContent = common;
        errorEl.hidden = !common;
        this.focusFirstError();
    }

    focusFirstError() {
        const errorEl = this.el.querySelector(
            ".o_myndaris_calculator_error:not(.o_myndaris_calculator_form_error):not([hidden])"
        );
        errorEl?.parentElement.querySelector("input, select")?.focus();
    }

    showThanks() {
        this.contactEl.remove();
        this.el.querySelector(".o_myndaris_calculator_open_contact").remove();
        this.el
            .querySelector(".o_myndaris_calculator_print")
            ?.classList.remove("o_myndaris_calculator_button_light");
        const thanksEl = this.el.querySelector(".o_myndaris_calculator_thanks");
        thanksEl.hidden = false;
        // Without the form, the focus would go back to the beginning of the page.
        thanksEl.focus({ preventScroll: true });
        thanksEl.scrollIntoView({ block: "nearest", behavior: this.getScrollBehavior() });
    }

    getScrollBehavior() {
        return matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
    }

    // Printing

    /**
     * Print only a sheet with the answers and the results, without the rest of the page.
     */
    print() {
        const { texts, website, fields } = this.config;
        this.sheetEl?.remove();
        this.sheetEl = this.createElement("div", "o_myndaris_calculator_sheet");
        const date = new Date().toLocaleDateString(document.documentElement.lang || undefined, { dateStyle: "long" });
        const titleEl = this.el.querySelector(".o_myndaris_calculator_title");
        const answers = fields
            .filter((field) => !this.fieldEls.get(field.code).hidden)
            .map((field) => ({ label: field.label, text: this.formatAnswer(field) }));
        this.sheetEl.append(
            this.createElement("p", "o_myndaris_calculator_sheet_head", `${website} · ${date}`),
            this.createElement("h1", "", titleEl.textContent),
            this.createElement("h2", "", texts.answers),
            this.createTable(answers),
            this.createElement("h2", "", texts.results),
            this.createTable(this.results)
        );
        const noteEl = this.el.querySelector(".o_myndaris_calculator_note");
        if (noteEl) {
            this.sheetEl.append(this.createElement("p", "o_myndaris_calculator_text", noteEl.textContent));
        }
        document.body.append(this.sheetEl);
        document.documentElement.classList.add(PRINTING_CLASS);
        window.addEventListener(
            "afterprint",
            () => {
                document.documentElement.classList.remove(PRINTING_CLASS);
                this.sheetEl.remove();
            },
            { once: true }
        );
        window.print();
    }

    createTable(lines) {
        const tableEl = this.createElement("table", "");
        for (const { label, text, isMain } of lines) {
            const rowEl = tableEl.insertRow();
            rowEl.classList.toggle("o_myndaris_calculator_sheet_main", !!isMain);
            rowEl.insertCell().textContent = label;
            rowEl.insertCell().textContent = text;
        }
        return tableEl;
    }

    createElement(tag, className, text = "") {
        const el = document.createElement(tag);
        el.className = className;
        el.textContent = text;
        return el;
    }
}
