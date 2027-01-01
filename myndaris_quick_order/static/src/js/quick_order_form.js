import { formatCurrency } from "@web/core/currency";
import { rpc } from "@web/core/network/rpc";

const URL = "/shop/quick-order";
const FIRST_ROWS = 5;
const MORE_ROWS = 5;
const PRINT_ROWS = 20;
const SEARCH_DELAY = 200;
const QUANTITY_DELAY = 400;
const MAX_FILE_SIZE = 500000;

let lastKey = 0;

/**
 * The form of the quick order page. It only draws what the server answers: products, prices, quantities and texts always
 * come from there.
 */
export class QuickOrderForm {
    constructor(el) {
        this.el = el;
        this.rows = [];
        this.busy = 0;
        this.texts = {};
        for (const textEl of this.find(".o_mqo_texts").content.querySelectorAll("[data-name]")) {
            this.texts[textEl.dataset.name] = textEl.textContent;
        }
        this.maxLines = parseInt(el.dataset.maxLines);
        this.currencyId = parseInt(el.dataset.currencyId);
        this.rowsEl = this.find(".o_mqo_rows");
        this.controller = new AbortController();
        const listen = (target, name, handler) =>
            target.addEventListener(name, handler.bind(this), { signal: this.controller.signal });
        listen(el, "click", this.onClick);
        listen(el, "input", this.onInput);
        listen(el, "change", this.onChange);
        listen(el, "keydown", this.onKeydown);
        listen(el, "paste", this.onPaste);
        listen(el, "submit", this.onSubmit);
        listen(el, "focusin", this.onFocusin);
        listen(el, "focusout", this.onFocusout);
        listen(el, "pointerdown", this.onPointerdown);
        listen(window, "beforeprint", this.fillSheet);
        listen(window, "pagehide", this.saveDraft);
        document.documentElement.classList.add("o_mqo_page");
        this.start();
    }

    destroy() {
        this.controller.abort();
        this.rows.forEach((row) => this.clearTimers(row));
        this.rowsEl.replaceChildren();
        document.documentElement.classList.remove("o_mqo_page");
    }

    async start() {
        this.addEmptyRows(FIRST_ROWS);
        this.find(".o_mqo_loading").hidden = true;
        for (const el of this.el.querySelectorAll(".o_mqo_tools [disabled], .o_mqo_paste [disabled]")) {
            el.disabled = false;
        }
        this.refresh();
        const draft = this.readDraft();
        await Promise.all([
            draft.length && this.addLines(draft).then((leftOut) => this.showLeftOut(leftOut)),
            this.el.dataset.signedIn && this.loadCustomer(),
        ]);
    }

    //--------------------------------------------------------------------------
    // Helpers
    //--------------------------------------------------------------------------

    find(selector, el = this.el) {
        return el.querySelector(selector);
    }

    copyPiece(name) {
        return this.find(`.o_mqo_${name}_template`).content.firstElementChild.cloneNode(true);
    }

    /** Write a text in an element, or hide it if there is nothing to say. */
    setText(el, text) {
        el.textContent = text || "";
        el.hidden = !text;
    }

    /** Ask the server. Without an answer, return the error to show. */
    async ask(route, params = {}) {
        try {
            return await rpc(`${URL}/${route}`, params, { silent: true });
        } catch {
            return { error: this.texts.connection };
        }
    }

    getRow(el) {
        const rowEl = el.closest(".o_mqo_row");
        return rowEl && this.rows.find((row) => row.el === rowEl);
    }

    isFilled(row) {
        return Boolean(row.productId || row.textEl.value.trim());
    }

    isReady(row) {
        return row.data?.status === "ok";
    }

    formatMoney(amount) {
        return formatCurrency(amount, this.currencyId);
    }

    //--------------------------------------------------------------------------
    // Rows
    //--------------------------------------------------------------------------

    addRow() {
        const el = this.copyPiece("row");
        const row = {
            key: `row${++lastKey}`,
            el,
            textEl: this.find(".o_mqo_text", el),
            unitsEl: this.find(".o_mqo_units", el),
            uomEl: this.find(".o_mqo_uom", el),
            choicesEl: this.find(".o_mqo_choices", el),
            suggestionsEl: this.find(".o_mqo_suggestions", el),
            productId: false,
            uomId: false,
            data: null,
            version: 0,
        };
        row.suggestionsEl.id = `o_mqo_suggestions_${row.key}`;
        row.textEl.setAttribute("aria-controls", row.suggestionsEl.id);
        this.rows.push(row);
        this.rowsEl.append(el);
        return row;
    }

    addEmptyRows(number) {
        for (let index = 0; index < number && this.rows.length < this.maxLines; index++) {
            this.addRow();
        }
        this.numberRows();
    }

    removeRow(row) {
        this.clearTimers(row);
        row.version++;
        row.el.remove();
        this.rows = this.rows.filter((other) => other !== row);
    }

    clearTimers(row) {
        clearTimeout(row.searchTimer);
        clearTimeout(row.quantityTimer);
    }

    /** Keep some empty lines at the end, so that there is always a place to write. */
    completeRows() {
        if (this.rows.length < FIRST_ROWS) {
            this.addEmptyRows(FIRST_ROWS - this.rows.length);
        } else if (this.isFilled(this.rows.at(-1))) {
            this.addEmptyRows(1);
        }
        this.numberRows();
    }

    numberRows() {
        this.rows.forEach((row, index) => {
            this.find(".o_mqo_number", row.el).textContent = index + 1;
            row.el.setAttribute("aria-label", `${this.texts.line} ${index + 1}`);
        });
    }

    /** Return what the server needs to know about a row. It works out the rest again. */
    getLine(row) {
        return {
            key: row.key,
            text: row.textEl.value,
            product_id: row.productId,
            uom_id: row.uomId,
            quantity: row.unitsEl.value,
        };
    }

    /** Ask the server for the product, the price and the stock of some rows. */
    async checkRows(rows) {
        rows = rows.filter((row) => this.isFilled(row));
        if (!rows.length) {
            this.refresh();
            return true;
        }
        for (const row of rows) {
            clearTimeout(row.quantityTimer);
            row.version++;
            row.el.classList.add("o_mqo_checking");
        }
        const versions = new Map(rows.map((row) => [row, row.version]));
        const answer = await this.ask("check", { lines: rows.map((row) => this.getLine(row)) });
        // The customer may have changed or removed some of them in the meantime.
        const current = rows.filter((row) => versions.get(row) === row.version && this.rows.includes(row));
        current.forEach((row) => row.el.classList.remove("o_mqo_checking"));
        if (answer.error) {
            this.showResult({ level: "danger", title: answer.error });
            return false;
        }
        this.applyLines(answer.lines, current);
        return true;
    }

    /** Draw the answer of the server. The repeated products come together in the first of their rows. */
    applyLines(lines, rows = this.rows) {
        for (const line of lines) {
            const row = rows.find((row) => row.key === line.key);
            if (row) {
                this.drawRow(row, line);
            }
            for (const key of line.merged_keys) {
                const merged = rows.find((row) => row.key === key);
                if (merged) {
                    this.removeRow(merged);
                }
            }
        }
        this.completeRows();
        this.refresh();
    }

    drawRow(row, data) {
        const { el } = row;
        const product = data.product;
        row.data = data;
        row.productId = product ? product.id : row.productId;
        row.uomId = data.uom_id || row.uomId;
        el.dataset.status = data.status;
        if (product) {
            row.textEl.value = product.reference || product.name;
        } else if (!row.textEl.value) {
            row.textEl.value = data.text;
        }
        row.textEl.setAttribute("aria-invalid", String(!["ok", "choose"].includes(data.status)));
        const isTyping = document.activeElement === row.unitsEl && row.quantityTyped;
        if (!isTyping || data.status !== "ok") {
            row.unitsEl.value = data.quantity;
        }
        const imageEl = this.find(".o_mqo_image", el);
        imageEl.hidden = !product;
        if (product) {
            imageEl.src = product.image;
        }
        const nameEl = this.find(".o_mqo_name", el);
        this.setText(nameEl, product && product.name);
        nameEl.href = product ? product.url : "#";
        const hasUnits = product && data.uoms.length > 1;
        this.find(".o_mqo_price", el).hidden = !data.price_text;
        this.find(".o_mqo_unit_price", el).textContent = data.price_text || "";
        this.setText(this.find(".o_mqo_list_price", el), data.list_price_text);
        this.find(".o_mqo_unit_name", el).textContent =
            product && data.uoms.length && !hasUnits ? ` / ${data.uoms[0].name}` : "";
        row.uomEl.hidden = !hasUnits;
        row.uomEl.replaceChildren(
            ...(hasUnits ? data.uoms.map((uom) => new Option(uom.name, uom.id, false, uom.id === data.uom_id)) : [])
        );
        this.setText(this.find(".o_mqo_stock", el), data.stock);
        const messageEl = this.find(".o_mqo_message", el);
        messageEl.hidden = !data.message;
        this.find("span", messageEl).textContent = data.message;
        const linkEl = this.find("a", messageEl);
        linkEl.hidden = !product || data.status === "ok";
        linkEl.href = product ? product.url : "#";
        row.choicesEl.hidden = !data.choices;
        row.choicesEl.replaceChildren(
            row.choicesEl.options[0],
            ...(data.choices || []).map(
                (choice) => new Option([choice.reference, choice.name].filter(Boolean).join(" · "), choice.id)
            )
        );
        const notesEl = this.find(".o_mqo_notes", el);
        notesEl.hidden = !data.notes.length;
        notesEl.replaceChildren(
            ...data.notes.map((note) => {
                const noteEl = document.createElement("li");
                noteEl.textContent = note;
                return noteEl;
            })
        );
        this.find(".o_mqo_amount", el).textContent = data.amount_text || "";
    }

    /** Forget the product of a row, because its reference is being written again. */
    forgetProduct(row) {
        row.version++;
        row.el.classList.remove("o_mqo_checking");
        if (row.data) {
            this.drawRow(row, { status: "", text: "", quantity: row.unitsEl.value, notes: [], uoms: [] });
        }
        Object.assign(row, { data: null, productId: false, uomId: false, resolving: null });
        delete row.el.dataset.status;
        row.textEl.removeAttribute("aria-invalid");
    }

    /** Update the totals, the buttons and the help with the rows of the form. */
    refresh() {
        const filled = this.rows.filter((row) => this.isFilled(row));
        this.rows.forEach((row) => row.el.classList.toggle("o_mqo_filled", this.isFilled(row)));
        const ready = filled.filter((row) => this.isReady(row));
        const pending = filled.filter((row) => row.data && !this.isReady(row));
        const units = ready.reduce((total, row) => total + row.data.quantity, 0);
        const total = this.formatMoney(ready.reduce((total, row) => total + row.data.amount, 0));
        this.find(".o_mqo_count_products").textContent = ready.length;
        this.find(".o_mqo_count_units").textContent = units;
        this.el.querySelectorAll(".o_mqo_total").forEach((el) => (el.textContent = total));
        this.el.querySelectorAll(".o_mqo_add").forEach((el) => (el.disabled = !ready.length || this.busy > 0));
        this.find(".o_mqo_count_pending").textContent = pending.length;
        this.find(".o_mqo_pending").hidden = !pending.length;
        this.find(".o_mqo_help").hidden = Boolean(filled.length);
        const filterEl = this.find(".o_mqo_filter");
        filterEl.hidden = !pending.length;
        if (!pending.length) {
            this.find("input", filterEl).checked = false;
        }
        this.rowsEl.classList.toggle("o_mqo_only_pending", this.find("input", filterEl).checked);
        const saveEl = this.find(".o_mqo_save button[type=submit]");
        if (saveEl) {
            saveEl.disabled = !ready.length;
        }
    }

    //--------------------------------------------------------------------------
    // Lists of lines
    //--------------------------------------------------------------------------

    /**
     * Put lines in the form: the draft, a saved list, a pasted one or the usual products. Those of a product that is
     * already in the form are added to its row.
     *
     * @returns {Object[]|null} the lines that do not fit, or nothing if the shop has not answered
     */
    async addLines(lines) {
        const empty = this.rows.filter((row) => !this.isFilled(row));
        const waiting = new Set();
        const repeated = new Map();
        const leftOut = [];
        for (const line of lines) {
            const productId = line.product_id || line.product?.id || false;
            const uomId = line.uom_id || false;
            const same = productId && this.rows.find((row) => this.isSameProduct(row, { productId, uomId }));
            if (same) {
                const sum = repeated.get(same) || { units: [this.readUnits(same.unitsEl.value)], lines: [] };
                sum.units.push(this.readUnits(line.quantity));
                sum.lines.push(line);
                repeated.set(same, sum);
                continue;
            }
            const row = empty.shift() || (this.rows.length < this.maxLines ? this.addRow() : null);
            if (!row) {
                leftOut.push(line);
                continue;
            }
            row.textEl.value = line.text || (line.product && line.product.name) || "";
            row.unitsEl.value = line.quantity;
            row.productId = productId;
            row.uomId = uomId;
            if (line.status) {
                this.drawRow(row, { ...line, key: row.key });
            } else {
                waiting.add(row);
            }
        }
        for (const [row, sum] of repeated) {
            const total = sum.units.reduce((result, units) => result + units, 0);
            sum.note = `${this.texts.repeated} ${sum.units.join(" + ")} = ${total}.`;
            row.unitsEl.value = total;
            waiting.add(row);
        }
        this.completeRows();
        this.refresh();
        const isChecked = await this.checkRows(this.rows.filter((row) => waiting.has(row)));
        for (const [row, { note, lines }] of repeated) {
            // Both the row and the answer line by line say where the quantity comes from.
            lines.forEach((line) => line.notes?.push(note));
            if (isChecked && row.data) {
                this.drawRow(row, { ...row.data, notes: [...row.data.notes, note] });
            }
        }
        this.saveDraft();
        return isChecked ? leftOut : null;
    }

    isSameProduct(row, other) {
        return Boolean(row.productId) && row.productId === other.productId && row.uomId === other.uomId;
    }

    /** Return the number of units of a text. Without a good one, the shop also counts 1. */
    readUnits(value) {
        const units = parseFloat(String(value).replace(",", "."));
        return units > 0 ? units : 1;
    }

    async importText(text) {
        this.setBusy(".o_mqo_paste_add", true, this.texts.reading);
        const answer = await this.ask("import", { text });
        this.setBusy(".o_mqo_paste_add", false);
        if (answer.error) {
            this.showResult({ level: "danger", title: answer.error });
            return false;
        }
        const leftOut = await this.addLines(answer.lines);
        if (!leftOut) {
            return true;
        }
        const lines = answer.lines.filter((line) => !leftOut.includes(line));
        const count = (...statuses) => lines.filter((line) => statuses.includes(line.status)).length;
        this.showResult({
            level: leftOut.length ? "warning" : answer.level,
            title: answer.title,
            badges: this.getBadges([
                ["ready", "success", count("ok")],
                ["not_found", "danger", count("not_found")],
                ["unavailable", "danger", count("unavailable")],
                ["choose", "warning", count("choose", "configure")],
                ["notes", "info", lines.filter((line) => line.notes.length).length],
                ["without_quantity", "secondary", answer.without_quantity],
                ["left_out", "warning", leftOut.length + answer.over_limit],
            ]),
            text: [leftOut.length && this.texts.limit, answer.notice].filter(Boolean).join(" "),
            lines: [...this.markLeftOut(leftOut), ...lines],
            isOpen: Boolean(leftOut.length),
        });
        return true;
    }

    /** Say which lines do not fit in the form, if there are any. */
    showLeftOut(leftOut, text = "") {
        if (leftOut?.length) {
            this.showResult({
                level: "warning",
                title: this.texts.limit,
                badges: this.getBadges([["left_out", "warning", leftOut.length]]),
                text,
                lines: this.markLeftOut(leftOut),
                isOpen: true,
            });
        }
    }

    markLeftOut(lines) {
        return lines.map((line) => ({ ...line, result: this.texts.left_out, notes: [] }));
    }

    async importFile(file) {
        if (!file) {
            return;
        }
        let text = null;
        if (file.size <= MAX_FILE_SIZE) {
            const bytes = new Uint8Array(await file.arrayBuffer());
            text = this.decode(bytes);
        }
        // Spreadsheets saved in their own format are not text.
        if (!text || text.includes("\u0000")) {
            this.showResult({ level: "danger", title: this.texts.file });
            return;
        }
        await this.importText(text);
    }

    decode(bytes) {
        if (bytes[0] === 0xff && bytes[1] === 0xfe) {
            return new TextDecoder("utf-16le").decode(bytes);
        }
        try {
            return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
        } catch {
            return new TextDecoder("windows-1252").decode(bytes);
        }
    }

    //--------------------------------------------------------------------------
    // Cart
    //--------------------------------------------------------------------------

    async addToCart() {
        const rows = this.rows.filter((row) => this.isFilled(row));
        rows.forEach((row) => this.clearTimers(row));
        // The answer replaces the rows: nobody changes them in the meantime.
        this.rowsEl.inert = true;
        this.setBusy(".o_mqo_add", true, this.texts.adding);
        const answer = await this.ask("add", { lines: rows.map((row) => this.getLine(row)) });
        this.rowsEl.inert = false;
        this.setBusy(".o_mqo_add", false);
        if (answer.error) {
            this.showResult({ level: "danger", title: answer.error });
            return;
        }
        for (const line of answer.lines) {
            if (line.status === "added") {
                line.merged_keys.push(line.key);
            }
        }
        this.applyLines(answer.lines.map((line) => (line.status === "added" ? { ...line, key: "" } : line)));
        if (answer.added) {
            this.updateCartIcon(answer.cart_quantity);
        }
        this.saveDraft();
        // Their rows are not in the form any more: this is the only place to read that the quantity is another one.
        const changed = answer.lines.filter((line) => line.status === "added" && line.notes.length);
        this.showResult({
            level: answer.added && !changed.length ? "success" : "warning",
            title: answer.title,
            badges: this.getBadges([["changed", "warning", changed.length]]),
            text: answer.notice,
            lines: [...changed, ...answer.lines.filter((line) => !changed.includes(line))],
            hasCart: Boolean(answer.added),
            isOpen: Boolean(changed.length),
        });
        this.find(".o_mqo_result").focus();
    }

    updateCartIcon(quantity) {
        sessionStorage.setItem("website_sale_cart_quantity", quantity);
        for (const el of document.querySelectorAll(".my_cart_quantity")) {
            el.textContent = quantity || "";
            el.classList.toggle("d-none", !quantity);
            el.closest("li.o_wsale_my_cart")?.classList.remove("d-none");
        }
    }

    /** Show that the shop is working, also in the buttons of that work. */
    setBusy(selector, isBusy, text = "") {
        this.busy += isBusy ? 1 : -1;
        this.el.classList.toggle("o_mqo_busy", this.busy > 0);
        this.el.setAttribute("aria-busy", String(this.busy > 0));
        this.find(".o_mqo_paste_add").disabled = this.busy > 0;
        for (const buttonEl of this.el.querySelectorAll(selector)) {
            buttonEl.dataset.label ??= buttonEl.textContent;
            buttonEl.textContent = isBusy ? text : buttonEl.dataset.label;
            if (isBusy) {
                const spinnerEl = document.createElement("span");
                spinnerEl.className = "spinner-border spinner-border-sm me-2";
                spinnerEl.setAttribute("aria-hidden", "true");
                buttonEl.prepend(spinnerEl);
            }
        }
        this.refresh();
    }

    /** Return the badges of an answer: how many lines there are of each kind. */
    getBadges(counts) {
        return counts
            .filter(([, , number]) => number)
            .map(([name, level, number]) => ({ level, text: this.texts[`count_${name}`].replace("%s", number) }));
    }

    /** Show the answer to what the customer has just done, over the form. */
    showResult({ level, title = "", text = "", badges = [], lines = [], hasCart = false, isOpen = false }) {
        const el = this.find(".o_mqo_result");
        el.className = `o_mqo_result alert alert-${level}`;
        el.tabIndex = -1;
        el.hidden = false;
        this.find(".o_mqo_result_title", el).textContent = title;
        this.find(".o_mqo_result_cart", el).hidden = !hasCart;
        this.setText(this.find(".o_mqo_result_text", el), text);
        const badgesEl = this.find(".o_mqo_result_badges", el);
        badgesEl.hidden = !badges.length;
        badgesEl.replaceChildren(
            ...badges.map((badge) => {
                const badgeEl = document.createElement("span");
                badgeEl.className = `badge text-bg-${badge.level}`;
                badgeEl.textContent = badge.text;
                return badgeEl;
            })
        );
        const detailsEl = this.find(".o_mqo_result_details", el);
        detailsEl.hidden = !lines.length;
        detailsEl.open = isOpen;
        this.find("ul", detailsEl).replaceChildren(
            ...lines.map((line) => {
                const lineEl = document.createElement("li");
                const nameEl = document.createElement("strong");
                nameEl.textContent = line.product ? line.product.reference || line.product.name : line.text;
                lineEl.append(nameEl, ` · ${[line.result, ...line.notes].filter(Boolean).join(" ")}`);
                return lineEl;
            })
        );
        if (level !== "info") {
            el.scrollIntoView({ block: "nearest" });
        }
    }

    //--------------------------------------------------------------------------
    // Search
    //--------------------------------------------------------------------------

    async search(row) {
        const text = row.textEl.value.trim();
        const version = ++row.version;
        if (text.length < 2) {
            this.closeSuggestions(row);
            return;
        }
        const answer = await this.ask("search", { text });
        if (version !== row.version || document.activeElement !== row.textEl) {
            return;
        }
        this.drawSuggestions(row, answer.products || []);
    }

    /** Draw the products found under the text. Without any, the list is closed. */
    drawSuggestions(row, products) {
        this.closeSuggestions(row);
        if (!products.length) {
            return;
        }
        row.suggestionsEl.replaceChildren(
            ...products.map((product, index) => {
                const el = this.copyPiece("suggestion");
                el.id = `${row.suggestionsEl.id}_${index}`;
                el.dataset.productId = product.id;
                this.find("img", el).src = product.image;
                this.find(".o_mqo_suggestion_name", el).textContent = product.name;
                this.find(".o_mqo_suggestion_reference", el).textContent = product.reference;
                return el;
            })
        );
        row.suggestionsEl.hidden = false;
        row.textEl.setAttribute("aria-expanded", "true");
    }

    closeSuggestions(row) {
        clearTimeout(row.searchTimer);
        row.suggestionsEl.hidden = true;
        row.suggestionsEl.replaceChildren();
        row.textEl.setAttribute("aria-expanded", "false");
        row.textEl.removeAttribute("aria-activedescendant");
    }

    moveSuggestion(row, step) {
        const options = [...row.suggestionsEl.children];
        const index = options.findIndex((el) => el.getAttribute("aria-selected") === "true");
        const next = options[(index + step + options.length + (index < 0 && step < 0 ? 1 : 0)) % options.length];
        options.forEach((el) => el.setAttribute("aria-selected", String(el === next)));
        row.textEl.setAttribute("aria-activedescendant", next.id);
        next.scrollIntoView({ block: "nearest" });
    }

    /** No product has exactly that reference or name: offer the similar ones, as while it is being written. */
    async suggestSimilar(row) {
        const { version } = row;
        const text = row.textEl.value.trim();
        const { products = [] } = await this.ask("search", { text });
        if (version !== row.version || !this.isWaiting(row)) {
            return;
        }
        // A wrong reference can be the beginning of another one, so those with numbers are never chosen alone.
        if (products.length === 1 && !/\d/.test(text)) {
            await this.chooseProduct(row, products[0].id);
            return;
        }
        row.textEl.focus();
        if (products.length) {
            this.drawRow(row, { ...row.data, message: this.texts.similar });
            this.drawSuggestions(row, products);
            this.moveSuggestion(row, 1);
        } else {
            row.textEl.select();
        }
    }

    chooseProduct(row, productId) {
        this.closeSuggestions(row);
        row.productId = productId;
        row.uomId = false;
        row.data = null;
        row.unitsEl.value ||= 1;
        this.focusUnits(row);
        return this.checkRows([row]);
    }

    /** Look for the product that is written in a row, if it has not been done yet. */
    async resolve(row) {
        this.closeSuggestions(row);
        if (row.data || !row.textEl.value.trim()) {
            return;
        }
        row.unitsEl.value ||= 1;
        row.resolving ||= this.checkRows([row]);
        await row.resolving;
        row.resolving = null;
    }

    //--------------------------------------------------------------------------
    // Keyboard
    //--------------------------------------------------------------------------

    focusUnits(row) {
        row.unitsEl.focus();
        row.unitsEl.select();
    }

    /** Return whether the customer is still waiting for the product of the row, without writing its quantity. */
    isWaiting(row) {
        return document.activeElement === row.unitsEl && !row.quantityTyped && this.rows.includes(row);
    }

    focusNextRow(row) {
        let next = this.rows[this.rows.indexOf(row) + 1];
        if (!next) {
            this.addEmptyRows(1);
            next = this.rows.at(-1);
        }
        if (next && next !== row) {
            next.textEl.focus();
            next.textEl.select();
        }
    }

    /** The same product in two rows: bring them together in the first one. */
    async joinRepeated(row) {
        const same = this.rows.filter((other) => this.isSameProduct(row, other));
        if (same.length > 1) {
            await this.checkRows(same);
        }
    }

    async onEnterText(row) {
        const selected = this.find("[aria-selected=true]", row.suggestionsEl);
        if (selected) {
            await this.chooseProduct(row, parseInt(selected.dataset.productId));
            return;
        }
        if (!row.textEl.value.trim()) {
            return;
        }
        row.unitsEl.value ||= 1;
        this.focusUnits(row);
        await this.resolve(row);
        if (!row.data || !this.isWaiting(row)) {
            return;
        }
        if (row.data.status === "ok" && row.data.match === "barcode") {
            // A barcode reader sends the code and Enter: be ready for the next one.
            this.focusNextRow(row);
            await this.joinRepeated(row);
        } else if (row.data.status === "choose") {
            row.choicesEl.focus();
        } else if (row.data.status === "not_found") {
            await this.suggestSimilar(row);
        } else if (row.data.status !== "ok") {
            row.textEl.focus();
            row.textEl.select();
        }
    }

    async onEnterUnits(row) {
        row.quantityTyped = false;
        this.focusNextRow(row);
        await this.checkRows([row]);
        await this.joinRepeated(row);
        this.saveDraft();
    }

    changeUnits(row, step) {
        const quantity = parseFloat(row.unitsEl.value.replace(",", ".")) || 0;
        row.unitsEl.value = Math.max(Math.round(quantity) + step, 1);
        row.quantityTyped = false;
        this.checkLater(row);
    }

    checkLater(row) {
        clearTimeout(row.quantityTimer);
        if (this.isFilled(row)) {
            row.quantityTimer = setTimeout(() => this.checkRows([row]), QUANTITY_DELAY);
        }
    }

    //--------------------------------------------------------------------------
    // Customer
    //--------------------------------------------------------------------------

    async loadCustomer() {
        const answer = await this.ask("customer");
        if (answer.error) {
            return;
        }
        this.drawLists(answer);
        this.usual = answer.products;
        this.find(".o_mqo_usual").hidden = !this.usual.length;
        this.find(".o_mqo_usual_products").replaceChildren(
            ...this.usual.map((product) => {
                const el = this.copyPiece("usual");
                el.dataset.productId = product.id;
                this.find("img", el).src = product.image;
                const nameEl = this.find(".o_mqo_usual_name", el);
                nameEl.textContent = product.name;
                nameEl.href = product.url;
                this.find(".o_mqo_usual_reference", el).textContent = product.reference ? `${product.reference} · ` : "";
                this.find(".o_mqo_usual_price", el).textContent = product.price_text;
                this.find(".o_mqo_usual_last", el).textContent = product.last_text;
                this.find(".o_mqo_usual_add span", el).textContent = product.quantity;
                return el;
            })
        );
    }

    async addUsual(products) {
        this.showLeftOut(
            await this.addLines(
                products.map(({ id, name, uom_id, quantity }) => ({ product_id: id, text: name, uom_id, quantity }))
            )
        );
    }

    /** Draw the saved lists, or the reason why the last change was not possible. */
    drawLists(answer) {
        const errorEl = this.find(".o_mqo_lists_error");
        this.setText(errorEl, answer.error);
        if (answer.error) {
            return;
        }
        this.find(".o_mqo_save_shared").hidden = !answer.can_share;
        this.find(".o_mqo_lists_empty").hidden = Boolean(answer.lists.length);
        this.find(".o_mqo_lists_items").replaceChildren(
            ...answer.lists.map((list) => {
                const el = this.copyPiece("list");
                el.dataset.listId = list.id;
                this.find(".o_mqo_list_name", el).textContent = list.name;
                this.find(".o_mqo_list_count", el).textContent = list.count_text;
                this.find(".o_mqo_list_shared", el).hidden = !list.is_shared;
                this.find(".o_mqo_list_owner", el).textContent = list.owner && ` · ${list.owner}`;
                this.find(".o_mqo_list_actions", el).hidden = !list.is_mine;
                this.find(".o_mqo_list_share", el).hidden = list.is_shared || !answer.can_share;
                this.find(".o_mqo_list_unshare", el).hidden = !list.is_shared;
                this.find(".o_mqo_list_form input", el).value = list.name;
                return el;
            })
        );
    }

    async saveList(replace = false) {
        const nameEl = this.find(".o_mqo_save_name");
        const replaceEl = this.find(".o_mqo_save_replace");
        const answer = await this.ask("list/save", {
            name: nameEl.value,
            is_shared: this.find(".o_mqo_save_shared input").checked,
            lines: this.rows.filter((row) => this.isFilled(row)).map((row) => this.getLine(row)),
            replace,
        });
        replaceEl.hidden = !answer.exists;
        if (answer.exists) {
            this.find("button", replaceEl).focus();
            return;
        }
        this.drawLists(answer);
        if (!answer.error) {
            nameEl.value = "";
        }
    }

    async openList(listId) {
        const answer = await this.ask("list/open", { list_id: listId });
        if (answer.error) {
            this.drawLists(answer);
            return;
        }
        const leftOut = await this.addLines(answer.lines);
        if (leftOut?.length) {
            this.showLeftOut(leftOut, answer.notice);
        } else if (leftOut && answer.notice) {
            this.showResult({ level: "warning", title: answer.notice });
        }
        this.find(".o_mqo_order").scrollIntoView({ block: "nearest" });
    }

    //--------------------------------------------------------------------------
    // Draft and printing
    //--------------------------------------------------------------------------

    /** Keep the form in this tab of the browser, to find it again after visiting the page of a product. */
    saveDraft() {
        const lines = this.rows
            .filter((row) => this.isFilled(row))
            .map((row) => {
                const { text, product_id, uom_id, quantity } = this.getLine(row);
                return { text, product_id, uom_id, quantity };
            });
        try {
            sessionStorage.setItem(this.el.dataset.storageKey, JSON.stringify(lines));
        } catch {
            // Without this memory, the form works all the same.
        }
    }

    /** Return the lines kept in the tab. Those written before signing in pass to the customer, only once. */
    readDraft() {
        const { storageKey, visitorStorageKey } = this.el.dataset;
        try {
            const lines = this.readLines(storageKey);
            if (lines.length || !visitorStorageKey) {
                return lines;
            }
            const visitorLines = this.readLines(visitorStorageKey);
            sessionStorage.removeItem(visitorStorageKey);
            return visitorLines;
        } catch {
            return [];
        }
    }

    readLines(key) {
        const lines = JSON.parse(sessionStorage.getItem(key));
        return Array.isArray(lines) ? lines : [];
    }

    /** Prepare the sheet: the lines of the form or, if it is empty, blank lines to write by hand. */
    fillSheet() {
        const rows = this.rows.filter((row) => this.isReady(row));
        const cells = rows.map((row) => {
            const { product, uoms, uom_id, quantity, price_text, amount_text } = row.data;
            const unit = uoms.length > 1 ? ` ${uoms.find((uom) => uom.id === uom_id)?.name || ""}` : "";
            return [product.reference, product.name, `${quantity}${unit}`, price_text, amount_text];
        });
        while (cells.length < PRINT_ROWS && !rows.length) {
            cells.push(["\u00a0", "", "", "", ""]);
        }
        this.find(".o_mqo_sheet tbody").replaceChildren(
            ...cells.map((texts) => {
                const lineEl = document.createElement("tr");
                lineEl.append(
                    ...texts.map((text, index) => {
                        const cellEl = document.createElement("td");
                        cellEl.textContent = text;
                        cellEl.classList.toggle("text-end", index > 1);
                        return cellEl;
                    })
                );
                return lineEl;
            })
        );
        this.find(".o_mqo_sheet").classList.toggle("o_mqo_sheet_blank", !rows.length);
    }

    //--------------------------------------------------------------------------
    // Events
    //--------------------------------------------------------------------------

    onClick(ev) {
        const suggestionEl = ev.target.closest(".o_mqo_suggestion");
        if (suggestionEl) {
            this.chooseProduct(this.getRow(suggestionEl), parseInt(suggestionEl.dataset.productId));
            return;
        }
        const buttonEl = ev.target.closest("button");
        if (!buttonEl) {
            return;
        }
        const is = (name) => buttonEl.classList.contains(`o_mqo_${name}`);
        const row = this.getRow(buttonEl);
        const listEl = buttonEl.closest(".o_mqo_list");
        if (is("less") || is("plus")) {
            this.changeUnits(row, is("plus") ? 1 : -1);
        } else if (is("remove")) {
            const index = this.rows.indexOf(row);
            this.removeRow(row);
            this.completeRows();
            this.refresh();
            this.rows[Math.min(index, this.rows.length - 1)].textEl.focus();
        } else if (is("more")) {
            const number = this.rows.length;
            this.addEmptyRows(MORE_ROWS);
            if (this.rows.length === number) {
                this.showResult({ level: "warning", title: this.texts.limit });
            } else {
                this.rows[number].textEl.focus();
            }
        } else if (is("clear")) {
            if (this.rows.filter((other) => this.isFilled(other)).length > 1 && !window.confirm(this.texts.clear)) {
                return;
            }
            [...this.rows].forEach((other) => this.removeRow(other));
            this.completeRows();
            this.refresh();
            this.saveDraft();
            this.rows[0].textEl.focus();
        } else if (is("print")) {
            this.fillSheet();
            window.print();
        } else if (is("add")) {
            this.addToCart();
        } else if (is("result_close")) {
            this.find(".o_mqo_result").hidden = true;
        } else if (is("example")) {
            const cells = [...this.el.querySelectorAll(".o_mqo_example_table tr")];
            this.importText(cells.map((tr) => [...tr.cells].map((cell) => cell.textContent).join("\t")).join("\n"));
        } else if (is("paste_add")) {
            const textEl = this.find(".o_mqo_paste_text");
            this.importText(textEl.value).then((isDone) => {
                if (isDone) {
                    textEl.value = "";
                }
            });
        } else if (is("usual_all")) {
            this.addUsual(this.usual);
        } else if (is("usual_add")) {
            const productId = parseInt(buttonEl.closest(".o_mqo_usual_item").dataset.productId);
            this.addUsual(this.usual.filter((product) => product.id === productId));
        } else if (is("save_replace_yes")) {
            this.saveList(true);
        } else if (listEl) {
            this.onClickList(listEl, is);
        }
    }

    async onClickList(listEl, is) {
        const params = { list_id: parseInt(listEl.dataset.listId) };
        if (is("list_open")) {
            await this.openList(params.list_id);
        } else if (is("list_rename")) {
            this.find(".o_mqo_list_view", listEl).hidden = true;
            this.find(".o_mqo_list_form", listEl).hidden = false;
            this.find(".o_mqo_list_form input", listEl).select();
        } else if (is("list_share") || is("list_unshare")) {
            this.drawLists(await this.ask("list/change", { ...params, is_shared: is("list_share") }));
        } else if (is("list_delete")) {
            const confirmEl = this.find(".o_mqo_list_confirm", listEl);
            confirmEl.hidden = !confirmEl.hidden;
        } else if (is("list_delete_yes")) {
            this.drawLists(await this.ask("list/delete", params));
        }
    }

    async onSubmit(ev) {
        ev.preventDefault();
        if (ev.target.matches(".o_mqo_save")) {
            await this.saveList();
        } else if (ev.target.matches(".o_mqo_list_form")) {
            this.drawLists(
                await this.ask("list/change", {
                    list_id: parseInt(ev.target.closest(".o_mqo_list").dataset.listId),
                    name: this.find("input", ev.target).value,
                })
            );
        }
    }

    onInput(ev) {
        const row = this.getRow(ev.target);
        if (row && ev.target === row.textEl) {
            this.forgetProduct(row);
            this.refresh();
            clearTimeout(row.searchTimer);
            row.searchTimer = setTimeout(() => this.search(row), SEARCH_DELAY);
        } else if (row && ev.target === row.unitsEl) {
            row.quantityTyped = true;
            this.checkLater(row);
        } else if (ev.target.matches(".o_mqo_save_name")) {
            this.find(".o_mqo_save_replace").hidden = true;
        }
    }

    onChange(ev) {
        const row = this.getRow(ev.target);
        if (row && ev.target === row.uomEl) {
            row.uomId = parseInt(row.uomEl.value);
            this.checkRows([row]).then(() => this.joinRepeated(row));
        } else if (row && ev.target === row.choicesEl && row.choicesEl.value) {
            this.chooseProduct(row, parseInt(row.choicesEl.value));
        } else if (ev.target.matches(".o_mqo_filter input")) {
            this.refresh();
        } else if (ev.target.matches(".o_mqo_file input")) {
            const [file] = ev.target.files;
            ev.target.value = "";
            this.importFile(file);
        }
    }

    onKeydown(ev) {
        const row = this.getRow(ev.target);
        if (!row || ev.isComposing) {
            return;
        }
        const isOpen = !row.suggestionsEl.hidden;
        if (ev.target === row.textEl) {
            if (ev.key === "Enter") {
                ev.preventDefault();
                this.onEnterText(row);
            } else if (isOpen && (ev.key === "ArrowDown" || ev.key === "ArrowUp")) {
                ev.preventDefault();
                this.moveSuggestion(row, ev.key === "ArrowDown" ? 1 : -1);
            } else if (isOpen && ev.key === "Escape") {
                ev.preventDefault();
                this.closeSuggestions(row);
            }
        } else if (ev.target === row.unitsEl) {
            if (ev.key === "Enter") {
                ev.preventDefault();
                this.onEnterUnits(row);
            } else if (ev.key === "ArrowUp" || ev.key === "ArrowDown") {
                ev.preventDefault();
                this.changeUnits(row, ev.key === "ArrowUp" ? 1 : -1);
            }
        }
    }

    /** Several lines or columns pasted in any reference are read as a list. */
    onPaste(ev) {
        const row = this.getRow(ev.target);
        const text = ev.clipboardData?.getData("text/plain") || "";
        if (row && ev.target === row.textEl && /[\t\n\r]/.test(text.trim())) {
            ev.preventDefault();
            this.importText(text);
        }
    }

    onFocusin(ev) {
        const row = this.getRow(ev.target);
        if (row && ev.target === row.unitsEl) {
            row.quantityTyped = false;
        }
    }

    onFocusout(ev) {
        const row = this.getRow(ev.target);
        if (!row) {
            return;
        }
        if (ev.target === row.textEl && !row.suggestionsEl.contains(ev.relatedTarget)) {
            if (!row.data && !row.productId) {
                this.resolve(row);
            } else {
                this.closeSuggestions(row);
            }
        } else if (ev.target === row.unitsEl && row.quantityTyped) {
            row.quantityTyped = false;
            this.checkRows([row]).then(() => this.joinRepeated(row));
        }
    }

    onPointerdown(ev) {
        // Keep the focus in the text while a product is chosen with the mouse.
        if (ev.target.closest(".o_mqo_suggestions")) {
            ev.preventDefault();
        }
    }
}
