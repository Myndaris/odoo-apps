import { Component, onMounted, onPatched, proxy, signal, t, useProps } from "@odoo/owl";
import { hasTouch } from "@web/core/browser/feature_detection";
import { formatCurrency } from "@web/core/currency";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { KeepLast, Mutex } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { getDataURLFromFile } from "@web/core/utils/urls";
import { formatFloat } from "@web/views/fields/formatters";
import { parseFloat } from "@web/views/fields/parsers";
import { ProductSearch } from "./product_search";

const SAMPLE_ROWS = 3;
const PAGE_SIZE = 100;
const PRODUCT_KINDS = ["reference", "barcode", "name"];

/**
 * Window to add many lines to a document: first the list is pasted, and then its columns and its rows are checked.
 * The server reads the table and finds the products. Here we only keep the decisions of the user for each row.
 */
export class PasteLinesDialog extends Component {
    static template = "myndaris_paste_lines.PasteLinesDialog";
    static components = { Dialog, ProductSearch };
    props = useProps({
        close: t.function(),
        info: t.object(),
        call: t.function(),
        onAdded: t.function(),
    });

    textRef = signal.ref();
    fileRef = signal.ref();

    setup() {
        this.notification = useService("notification");
        this.keepLast = new KeepLast();
        this.mutex = new Mutex();
        // What the user has decided for each row: product, quantity, unit, type…
        this.decisions = {};
        this.source = {};
        this.checkNumber = 0;
        this.state = proxy({
            table: null,
            results: [],
            text: "",
            busy: 0,
            isDragging: false,
            usePrices: false,
            merge: false,
            remember: true,
            onlyPending: false,
            pageSize: PAGE_SIZE,
            editing: null,
            hasChoices: false,
        });
        onPatched(() => this.restoreFocus());
        onMounted(() => !hasTouch() && this.textRef()?.focus());
    }

    /** Put the focus in an element of the window as soon as it is shown, when the one that had it disappears. */
    restoreFocus() {
        const element = this.nextFocus && document.querySelector(`.o_myndaris_paste_dialog ${this.nextFocus}`);
        if (element) {
            this.nextFocus = null;
            element.focus();
        }
    }

    // ----- First step: the list -----

    onPaste(ev) {
        const text = ev.clipboardData?.getData("text/plain");
        if (text?.trim() && !this.state.text.trim()) {
            ev.preventDefault();
            this.state.text = text;
            this.readText();
        }
    }

    onTextInput(ev) {
        this.state.text = ev.target.value;
    }

    readText() {
        return this.read({ text: this.state.text });
    }

    onDrop(ev) {
        this.state.isDragging = false;
        const [file] = ev.dataTransfer.files;
        if (file) {
            this.readFile(file);
        } else if (ev.dataTransfer.getData("text/plain")) {
            this.state.text = ev.dataTransfer.getData("text/plain");
            this.readText();
        }
    }

    openFile() {
        this.fileRef().click();
    }

    onFileChange(ev) {
        const [file] = ev.target.files;
        ev.target.value = "";
        if (file) {
            this.readFile(file);
        }
    }

    async readFile(file) {
        if (file.size > this.props.info.max_file) {
            this.notification.add(_t("The file is too big. The limit is %s MB.", Math.floor(this.props.info.max_file / 1024 / 1024)), {
                type: "danger",
            });
            return;
        }
        const url = await getDataURLFromFile(file);
        await this.read({ file: url.split(",")[1] || "", name: file.name });
    }

    async work(promise) {
        this.state.busy++;
        try {
            return await promise;
        } finally {
            this.state.busy--;
        }
    }

    async read(source, options = {}) {
        // The promise of a reading that is replaced by another one never ends, so its work is counted before
        const table = await this.keepLast.add(this.work(this.props.call("myndaris_paste_read", source, options)));
        this.source = source;
        if (!this.state.table) {
            this.nextFocus = ".o_myndaris_paste_start";
        }
        this.titleRow = Math.max(table.header, 0);
        this.state.table = table;
        this.resetDecisions();
        await this.check();
    }

    resetDecisions() {
        this.decisions = {};
        Object.assign(this.state, { results: [], editing: null, onlyPending: false, pageSize: PAGE_SIZE, hasChoices: false });
    }

    back() {
        this.checkNumber++;
        // The answer of a reading that has not finished would open this step again
        this.keepLast.add(Promise.resolve());
        this.nextFocus = hasTouch() ? null : "#myndaris_paste_text";
        this.state.table = null;
        this.resetDecisions();
    }

    // ----- Second step: the columns -----

    get sampleRows() {
        const { rows, header } = this.state.table;
        return rows.slice(header + 1, header + 1 + SAMPLE_ROWS);
    }

    get hasPrices() {
        const { columns } = this.state.table;
        return columns.includes("price") || columns.includes("discount");
    }

    /** In a list with quantities, the products without one have not been ordered. */
    get hasQuantities() {
        const { rows, header, columns } = this.state.table;
        const position = columns.indexOf("quantity");
        return position >= 0 && rows.slice(header + 1).some((row) => /[1-9]/.test(row[position]));
    }

    get hasProductColumn() {
        return this.state.table.columns.some((kind) => PRODUCT_KINDS.includes(kind));
    }

    getTitle(index) {
        const { rows, header } = this.state.table;
        return header >= 0 ? rows[header][index] : "";
    }

    onColumnChange(index, ev) {
        const { columns } = this.state.table;
        const kind = ev.target.value;
        // Only one column of each kind, except the texts
        columns.forEach((other, position) => {
            if (other === kind && position !== index && !["ignore", "description"].includes(kind)) {
                columns[position] = "ignore";
            }
        });
        columns[index] = kind;
        this.resetDecisions();
        this.check();
    }

    onHeaderChange(ev) {
        this.state.table.header = ev.target.checked ? this.titleRow : -1;
        this.resetDecisions();
        this.check();
    }

    onSeparatorChange(ev) {
        this.read(this.source, { separator: ev.target.value });
    }

    onSheetChange(ev) {
        this.read(this.source, { sheet: Number(ev.target.value) });
    }

    onDecimalChange(ev) {
        Object.assign(this.state.table, { decimal: ev.target.value, is_certain: true });
        this.check();
    }

    onOptionChange(name, ev) {
        this.state[name] = ev.target.checked;
        if (name !== "remember") {
            this.check();
        }
    }

    // ----- Second step: the rows -----

    buildRows(indexes) {
        const { rows, header, columns } = this.state.table;
        const result = [];
        for (let index = header + 1; index < rows.length; index++) {
            if (indexes && !indexes.includes(index)) {
                continue;
            }
            const row = { index };
            columns.forEach((kind, position) => {
                const text = rows[index][position];
                if (kind !== "ignore" && text) {
                    row[kind] = row[kind] ? `${row[kind]}\n${text}` : text;
                }
            });
            result.push({ ...row, ...this.decisions[index] });
        }
        return result;
    }

    get options() {
        const { decimal, is_certain, separator, is_copied } = this.state.table;
        return {
            decimal,
            is_certain,
            use_prices: this.state.usePrices && this.hasPrices,
            merge: this.state.merge,
            remember: this.state.remember,
            has_quantities: this.hasQuantities,
            is_email: separator === "email",
            is_copied,
        };
    }

    /** Ask the server what each row will be. Without indexes, all of them. */
    async check(indexes) {
        if (!indexes || this.state.merge) {
            indexes = null;
            this.checkNumber++;
        }
        const number = this.checkNumber;
        await this.work(
            this.mutex.exec(async () => {
                if (number !== this.checkNumber || !this.hasProductColumn) {
                    return;
                }
                const results = await this.props.call("myndaris_paste_check", this.buildRows(indexes), this.options);
                if (number !== this.checkNumber) {
                    return;
                }
                if (indexes) {
                    for (const result of results) {
                        this.state.results[this.state.results.findIndex((other) => other.index === result.index)] = result;
                    }
                } else {
                    this.state.results = results;
                }
            })
        );
    }

    decide(indexes, values) {
        for (const index of indexes) {
            this.decisions[index] = { ...this.decisions[index], ...values };
        }
        this.state.editing = null;
        this.state.hasChoices = Object.values(this.decisions).some((decision) => decision.product_id);
        return this.check(indexes);
    }

    isPending(result) {
        return ["problem", "warning"].includes(result.state) && result.type !== "merged";
    }

    /** Rows of the same product, when they are not added up. */
    get repeated() {
        const rowsByKey = {};
        for (const result of this.state.results) {
            if (result.type === "product" && result.key) {
                (rowsByKey[result.key] ||= []).push(result.index);
            }
        }
        return Object.values(rowsByKey).filter((indexes) => indexes.length > 1);
    }

    get hasRepeated() {
        return this.state.merge || this.repeated.length > 0;
    }

    get filteredResults() {
        return this.state.onlyPending ? this.state.results.filter((result) => this.isPending(result)) : this.state.results;
    }

    get visibleResults() {
        const repeated = {};
        for (const indexes of this.repeated) {
            for (const index of indexes) {
                repeated[index] = indexes.filter((other) => other !== index).map((other) => other + 1);
            }
        }
        return this.filteredResults
            .slice(0, this.state.pageSize)
            .map((result) => ({ ...result, repeated: repeated[result.index]?.slice(0, 10).join(", ") }));
    }

    get summary() {
        const summary = { lines: 0, texts: 0, skipped: 0, problems: 0, pending: 0, missing: [], units: [], withoutQuantity: [], total: 0 };
        for (const result of this.state.results) {
            summary.pending += this.isPending(result) ? 1 : 0;
            if (result.state === "problem") {
                summary.problems++;
                if (result.can_create) {
                    summary.missing.push(result.index);
                } else if (result.product && !result.unit) {
                    summary.units.push(result.index);
                }
            } else if (result.type === "product") {
                summary.lines++;
                summary.total += result.subtotal;
            } else if (["section", "note"].includes(result.type)) {
                summary.texts++;
            } else if (result.type === "skip") {
                summary.skipped++;
                if (result.no_quantity) {
                    summary.withoutQuantity.push(result.index);
                }
            }
        }
        return summary;
    }

    getSource(result) {
        const { rows, columns } = this.state.table;
        const texts = PRODUCT_KINDS.map((kind) => rows[result.index][columns.indexOf(kind)]).filter(Boolean);
        return texts.length ? texts : rows[result.index].filter(Boolean).slice(0, 2);
    }

    getBadge(result) {
        if (result.type === "skip") {
            return { label: _t("Skipped"), className: "text-bg-secondary" };
        } else if (result.type === "merged") {
            return { label: _t("Added up"), className: "text-bg-secondary" };
        } else if (result.state === "problem") {
            return { label: _t("Pending"), className: "text-bg-danger" };
        } else if (result.state === "warning") {
            return { label: _t("Check it"), className: "text-bg-warning" };
        }
        return { label: _t("Ready"), className: "text-bg-success" };
    }

    getAction(result) {
        return result.create ? "create" : result.type;
    }

    formatQuantity(number) {
        return formatFloat(number, { digits: [16, 6], trailingZeros: false });
    }

    formatUnitPrice(number) {
        return formatCurrency(number, this.props.info.currency_id, { digits: [16, 6], minDigits: 2 });
    }

    formatPrice(number) {
        return formatCurrency(number, this.props.info.currency_id);
    }

    onActionChange(result, ev) {
        const create = ev.target.value === "create";
        this.decide([result.index], { type: create ? "product" : ev.target.value, create, ...(create ? { product_id: false } : {}) });
    }

    async onProductSelect(result, product) {
        // The other rows with the same text have the same product
        const getText = (row) => this.getSource(row).join("\n").toLowerCase();
        const others = this.state.results
            .filter((other) => other.index !== result.index && other.type === "product" && other.state === "problem")
            .filter((other) => !other.product && getText(other) === getText(result))
            .map((other) => other.index);
        await this.decide([result.index, ...others], { type: "product", create: false, product_id: product.id, unit_id: false });
        if (others.length) {
            this.notification.add(_t("Also used in the other rows with the same text: %s", others.length), { type: "info" });
        }
        this.nextFocus = hasTouch() ? null : `tr[data-row="${result.index + 1}"] .o_myndaris_paste_quantity input`;
        this.restoreFocus();
    }

    onCandidateChange(result, ev) {
        if (ev.target.value === "search") {
            this.state.editing = result.index;
        } else if (ev.target.value) {
            this.onProductSelect(result, { id: Number(ev.target.value) });
        }
    }

    onQuantityChange(result, ev) {
        try {
            this.decide([result.index], { quantity: parseFloat(ev.target.value) });
        } catch {
            ev.target.value = this.formatQuantity(result.quantity);
            this.notification.add(_t("The quantity has to be a number."), { type: "danger" });
        }
    }

    onUnitChange(result, ev) {
        this.decide([result.index], { unit_id: ev.target.value });
    }

    edit(result) {
        this.state.editing = this.state.editing === result.index ? null : result.index;
    }

    searchProducts(text) {
        return this.props.call("myndaris_paste_search", text);
    }

    skipProblems() {
        return this.decide(
            this.state.results.filter((result) => result.state === "problem").map((result) => result.index),
            { type: "skip" }
        );
    }

    createMissing() {
        return this.decide(this.summary.missing, { type: "product", create: true, product_id: false });
    }

    useProductUnits() {
        const indexes = this.summary.units;
        for (const result of this.state.results) {
            if (indexes.includes(result.index)) {
                this.decisions[result.index] = { ...this.decisions[result.index], unit_id: result.units[0].id };
            }
        }
        return this.decide(indexes, {});
    }

    useOneInRows() {
        return this.decide(this.summary.withoutQuantity, { type: "product", quantity: 1 });
    }

    showMore() {
        this.state.pageSize += PAGE_SIZE * 2;
    }

    async add() {
        const result = await this.work(this.mutex.exec(() => this.props.call("myndaris_paste_add", this.buildRows(), this.options)));
        this.props.close();
        await this.props.onAdded(result);
    }
}
