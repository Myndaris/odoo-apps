import { Component, onMounted, onWillStart, useRef, useState } from "@odoo/owl";
import { hasTouch } from "@web/core/browser/feature_detection";
import { Dialog } from "@web/core/dialog/dialog";
import { localization } from "@web/core/l10n/localization";
import { _t } from "@web/core/l10n/translation";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { useDebounced } from "@web/core/utils/timing";
import { formatMtmNumber, parseMtmMeasure, parseMtmNumber } from "../core/mtm_numbers";

const METRES = { mm: 0.001, cm: 0.01, m: 1 };

/**
 * Asks for the measures and the extras of a product and shows its price at once.
 * Without `save` it is a calculator, to try the prices of a product.
 */
export class MtmDialog extends Component {
    static template = "myndaris_made_to_measure.MtmDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        productId: Number,
        // Company, pricelist, currency, date, unit of measure and attributes of the quotation line
        order: { type: Object, optional: true },
        // Measures, extras, reference and quantity of the quotation line
        values: { type: Object, optional: true },
        canAddAnother: { type: Boolean, optional: true },
        save: { type: Function, optional: true },
        editOptions: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.keepLast = new KeepLast();
        this.root = useRef("root");
        this.state = useState({
            width: "",
            height: "",
            reference: "",
            quantity: "1",
            choices: {},
            extras: {},
            quote: null,
            isChecked: false,
            added: 0,
        });
        this.updateQuote = useDebounced(() => this.loadQuote(), 250);
        onWillStart(async () => {
            this.form = await this.orm.call("product.product", "mtm_get_dialog_data", [[this.props.productId]]);
            this.setValues(this.props.values || {});
            await this.loadQuote();
        });
        // On touch screens the keyboard would hide half of the window
        onMounted(() => !hasTouch() && this.focus("width"));
    }

    get title() {
        return this.props.save ? _t("Measures: %s", this.form.name) : _t("Try a size: %s", this.form.name);
    }

    get addedMessage() {
        return _t("Lines added: %s. Enter the measures of the next piece.", this.state.added);
    }

    get errors() {
        return this.state.quote?.errors || {};
    }

    /** Errors of the measures that are still empty are shown only after trying to save. */
    getError(name) {
        return this.state.isChecked || this.parseMeasure(name) ? this.errors[name] : "";
    }

    /** Whether the measures or the extras are not the ones of the line, so its price has to be calculated again. */
    get hasNewSize() {
        const { saved } = this;
        const { width, height, extraIds } = this.getValues();
        return (
            !saved.width ||
            this.state.added > 0 ||
            width !== saved.width ||
            height !== saved.height ||
            extraIds.length !== saved.extraIds.length ||
            extraIds.some((id) => !saved.extraIds.includes(id))
        );
    }

    get replacesManualPrice() {
        return this.props.values?.hasManualPrice && !this.state.added && this.hasNewSize;
    }

    parse(text) {
        return parseMtmNumber(text, localization.thousandsSep) || 0;
    }

    parseMeasure(name) {
        const { min, max } = this.form.measures.find((measure) => measure.name === name) || {};
        return parseMtmMeasure(this.state[name], localization.thousandsSep, min, max) || 0;
    }

    format(number) {
        return number ? formatMtmNumber(number, localization.decimalPoint) : "";
    }

    setValues({ width, height, unit, extraIds, reference, quantity }) {
        const factor = unit ? METRES[unit] / METRES[this.form.unit] : 1;
        this.state.width = this.format(width * factor);
        this.state.height = this.format(height * factor);
        this.state.reference = reference || "";
        this.state.quantity = this.format(quantity || 1);
        for (const { id, options, default: defaultId } of this.form.choices) {
            this.state.choices[id] = options.find((option) => extraIds?.includes(option.id))?.id || defaultId;
        }
        for (const extra of this.form.extras) {
            this.state.extras[extra.id] = width ? extraIds.includes(extra.id) : extra.default;
        }
        const values = this.getValues();
        this.saved = { width: values.width, height: values.height, extraIds: extraIds || [] };
    }

    getValues() {
        const { choices, extras } = this.state;
        return {
            width: this.parseMeasure("width"),
            height: this.parseMeasure("height"),
            unit: this.form.unit,
            extraIds: [
                ...this.form.choices.map((choice) => choices[choice.id]),
                ...this.form.extras.filter((extra) => extras[extra.id]).map((extra) => extra.id),
            ],
            reference: this.state.reference.trim(),
            quantity: this.parse(this.state.quantity) || 1,
        };
    }

    async loadQuote() {
        const { width, height, extraIds, quantity } = this.getValues();
        this.state.quote = await this.keepLast.add(
            this.orm.call("product.product", "mtm_get_quote", [
                [this.props.productId],
                width,
                height,
                extraIds,
                this.props.order ? { ...this.props.order, quantity } : null,
            ])
        );
    }

    onInput(name, ev) {
        this.state[name] = ev.target.value;
        this.updateQuote();
    }

    onReferenceInput(ev) {
        this.state.reference = ev.target.value;
    }

    onChoiceChange(choiceId, extraId) {
        this.state.choices[choiceId] = extraId;
        this.updateQuote();
    }

    onExtraChange(extraId, ev) {
        this.state.extras[extraId] = ev.target.checked;
        this.updateQuote();
    }

    onKeydown(ev) {
        if (ev.key === "Enter" && ev.target.type === "text" && this.props.save) {
            ev.preventDefault();
            this.save(false);
        }
    }

    async save(addAnother) {
        this.updateQuote.cancel();
        await this.loadQuote();
        this.state.isChecked = true;
        if (Object.keys(this.errors).length) {
            this.focus(this.errors.width || !this.errors.height ? "width" : "height");
            return;
        }
        await this.props.save({ ...this.getValues(), hasNewSize: this.hasNewSize });
        if (!addAnother) {
            this.props.close();
            return;
        }
        Object.assign(this.state, {
            width: "",
            height: "",
            reference: "",
            quantity: "1",
            isChecked: false,
            added: this.state.added + 1,
        });
        this.focus("width");
        await this.loadQuote();
    }

    focus(name) {
        this.root.el.querySelector(`[name="mtm_${name}"]`)?.select();
    }

    editOptions() {
        this.props.close();
        this.props.editOptions();
    }
}
