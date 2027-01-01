import { x2ManyCommands } from "@web/core/orm_plugin";
import { patch } from "@web/core/utils/patch";
import { SaleLabelTextField } from "@sale/js/sale_label_text/sale_label_text";
import { SaleOrderLineProductField } from "@sale/js/sale_product_field/sale_product_field";
import { getCustomPtavs } from "@sale/js/sale_utils";
import { canEditMeasures, openMeasures } from "./mtm_line";

/**
 * The product of a line can be chosen in its own column or in the description, with the same behavior.
 */
const madeToMeasureMixin = () => ({
    get isMadeToMeasure() {
        return this.props.record.data.mtm_enabled;
    },

    get hasConfigurationButton() {
        return this.isMadeToMeasure ? canEditMeasures(this.props.record) : super.hasConfigurationButton;
    },

    async onEditConfiguration() {
        if (this.isMadeToMeasure) {
            this._openMtmDialog(true);
        } else {
            await super.onEditConfiguration();
        }
    },

    async _onProductUpdate() {
        await super._onProductUpdate();
        if (this.isMadeToMeasure) {
            this._openMtmDialog(false);
        }
    },

    /**
     * Ask for the measures of the line.
     *
     * @param {boolean} edit - whether the line was already in the quotation. The others are removed on cancel.
     */
    _openMtmDialog(edit) {
        const record = this.props.record;
        const lines = this._getOrderLines();
        openMeasures(this.dialog, record, {
            addLine: lines.records.includes(record) ? (line) => this._addMtmLine(lines, line) : undefined,
            editOptions: edit && super.hasConfigurationButton ? () => super.onEditConfiguration() : undefined,
            onCancel: () => {
                if (!edit && !record.data.mtm_width) {
                    lines.delete(record);
                }
            },
        });
    },

    /**
     * Add a line below with the same product and the same options.
     */
    async _addMtmLine(lines, previousLine) {
        const { data } = previousLine;
        const customValues = await getCustomPtavs(this.orm, data);
        const line = await lines.addNewRecordAtIndex(lines.records.indexOf(previousLine), { mode: "readonly" });
        await line.update({
            product_id: data.product_id,
            product_no_variant_attribute_value_ids: [
                x2ManyCommands.set(data.product_no_variant_attribute_value_ids.currentIds),
            ],
            product_custom_attribute_value_ids: [
                x2ManyCommands.set([]),
                ...customValues.map(({ id, value }) =>
                    x2ManyCommands.create(undefined, {
                        custom_product_template_attribute_value_id: [id, ""],
                        custom_value: value,
                    })
                ),
            ],
        });
        return line;
    },
});

patch(SaleOrderLineProductField.prototype, madeToMeasureMixin());
patch(SaleLabelTextField.prototype, madeToMeasureMixin());
