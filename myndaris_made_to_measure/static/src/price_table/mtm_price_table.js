import { Component, useRef, useState } from "@odoo/owl";
import { localization } from "@web/core/l10n/localization";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { formatMtmNumber, parseMtmNumber } from "../core/mtm_numbers";

const MAX_STEPS = 100;

/**
 * Cells copied from a spreadsheet, as rows of texts.
 */
export function splitCells(text) {
    const rows = text.replace(/\r/g, "").split("\n").filter((row) => row.trim());
    const separator = rows.some((row) => row.includes("\t")) ? "\t" : ";";
    return rows.map((row) => row.split(separator));
}

/**
 * Prices by width and height. The value is `{ widths, heights, prices }`, with a row of prices for each height.
 */
export class MtmPriceTable extends Component {
    static template = "myndaris_made_to_measure.MtmPriceTable";
    static props = { ...standardFieldProps };

    setup() {
        this.notification = useService("notification");
        this.root = useRef("root");
        this.pasteArea = useRef("pasteArea");
        this.state = useState({ isPasting: false, error: "" });
    }

    get table() {
        return this.props.record.data[this.props.name] || { widths: [], heights: [], prices: [] };
    }

    get unit() {
        return this.props.record.data.mtm_uom;
    }

    get widthLabel() {
        return this.props.record.data.mtm_width_label || _t("Width");
    }

    get heightLabel() {
        return this.props.record.data.mtm_height_label || _t("Height");
    }

    format(number) {
        return formatMtmNumber(number, localization.decimalPoint);
    }

    parse(text) {
        return parseMtmNumber(text, localization.thousandsSep);
    }

    /** Save the table with its steps from smallest to largest. */
    async update({ widths, heights, prices }) {
        const sortSteps = (steps) => steps.map((step, index) => index).sort((a, b) => steps[a] - steps[b]);
        const columns = sortSteps(widths);
        const rows = sortSteps(heights);
        const table = {
            widths: columns.map((column) => widths[column]),
            heights: rows.map((row) => heights[row]),
            prices: rows.map((row) => columns.map((column) => prices[row][column])),
        };
        await this.props.record.update({ [this.props.name]: table.widths.length || table.heights.length ? table : false });
    }

    copyTable() {
        const { widths, heights, prices } = this.table;
        return { widths: [...widths], heights: [...heights], prices: prices.map((row) => [...row]) };
    }

    // -- Cells --------------------------------------------------------------------------------------------------------

    onStepChange(axis, index, ev) {
        const table = this.copyTable();
        const value = this.parse(ev.target.value);
        if (!value || value < 0 || table[axis].some((step, other) => other !== index && step === value)) {
            this.notification.add(_t("Each width and each height must be a different number."), { type: "warning" });
            ev.target.value = this.format(table[axis][index]);
            return;
        }
        table[axis][index] = value;
        this.update(table);
    }

    onPriceChange(row, column, ev) {
        const table = this.copyTable();
        const value = this.parse(ev.target.value);
        table.prices[row][column] = value && value > 0 ? value : null;
        ev.target.value = this.format(table.prices[row][column]);
        this.update(table);
    }

    addStep(axis) {
        const table = this.copyTable();
        const steps = table[axis];
        const last = steps.at(-1) || 0;
        steps.push(last + (last - (steps.at(-2) || 0) || 1));
        if (axis === "widths") {
            table.prices.forEach((row) => row.push(null));
        } else {
            table.prices.push(table.widths.map(() => null));
        }
        this.update(table);
    }

    removeStep(axis, index) {
        const table = this.copyTable();
        table[axis].splice(index, 1);
        if (axis === "widths") {
            table.prices.forEach((row) => row.splice(index, 1));
        } else {
            table.prices.splice(index, 1);
        }
        this.update(table.widths.length && table.heights.length ? table : { widths: [], heights: [], prices: [] });
    }

    /** Move through the prices with the keyboard, as in a spreadsheet. */
    onKeydown(row, column, ev) {
        const move = { ArrowUp: -1, ArrowDown: 1, Enter: 1 }[ev.key];
        if (move) {
            ev.preventDefault();
            ev.stopPropagation();
            this.root.el.querySelector(`[data-cell="${row + move}-${column}"]`)?.select();
        }
    }

    /** Several cells pasted on a price fill the table from there. */
    onPaste(row, column, ev) {
        const text = ev.clipboardData.getData("text/plain").replace(/[\r\n]+$/, "");
        if (!/[\t\n]/.test(text)) {
            return;
        }
        ev.preventDefault();
        const table = this.copyTable();
        splitCells(text).forEach((cells, rowOffset) => {
            cells.forEach((cell, columnOffset) => {
                if (table.prices[row + rowOffset]?.[column + columnOffset] !== undefined) {
                    table.prices[row + rowOffset][column + columnOffset] = this.parse(cell) || null;
                }
            });
        });
        this.update(table);
    }

    // -- Whole table ---------------------------------------------------------------------------------------------------

    startTable() {
        const steps = { mm: [500, 1000, 1500], cm: [50, 100, 150], m: [0.5, 1, 1.5] }[this.unit] || [50, 100, 150];
        this.update({ widths: steps, heights: [...steps], prices: steps.map(() => steps.map(() => null)) });
    }

    swapTable() {
        const { widths, heights, prices } = this.copyTable();
        this.update({
            widths: heights,
            heights: widths,
            prices: widths.map((width, column) => heights.map((height, row) => prices[row][column])),
        });
    }

    togglePasting() {
        this.state.isPasting = !this.state.isPasting;
        this.state.error = "";
    }

    async applyPaste() {
        const [firstRow = [], ...rows] = splitCells(this.pasteArea.el.value);
        const widths = firstRow.slice(1).map((cell) => this.parse(cell));
        const heights = rows.map((row) => this.parse(row[0]));
        const steps = [...widths, ...heights];
        this.state.error = "";
        if (!widths.length || !heights.length) {
            this.state.error = _t("Copy the whole table: the widths in the first row and the heights in the first column.");
        } else if (steps.some((step) => !step || step < 0)) {
            this.state.error = _t("The first row must have only widths, and the first column only heights.");
        } else if (new Set(widths).size !== widths.length || new Set(heights).size !== heights.length) {
            this.state.error = _t("There are repeated widths or heights.");
        } else if (widths.length > MAX_STEPS || heights.length > MAX_STEPS) {
            this.state.error = _t("The table cannot have more than %s widths or heights.", MAX_STEPS);
        }
        if (this.state.error) {
            return;
        }
        await this.update({
            widths,
            heights,
            prices: rows.map((row) => widths.map((width, column) => this.parse(row[column + 1]) || null)),
        });
        this.state.isPasting = false;
    }
}

registry.category("fields").add("mtm_price_table", {
    component: MtmPriceTable,
    displayName: _t("Price table by width and height"),
    supportedTypes: ["json"],
    fieldDependencies: [
        { name: "mtm_uom", type: "selection" },
        { name: "mtm_width_label", type: "char" },
        { name: "mtm_height_label", type: "char" },
    ],
});
