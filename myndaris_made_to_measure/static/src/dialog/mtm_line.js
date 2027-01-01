import { Component, useProps } from "@odoo/owl";
import { serializeDateTime } from "@web/core/l10n/dates";
import { x2ManyCommands } from "@web/core/orm_plugin";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { MtmDialog } from "./mtm_dialog";

/**
 * Whether the measures of a line can be entered or corrected: not in a locked order nor in an invoiced line.
 */
export function canEditMeasures({ data, model: { root } }) {
    return Boolean(
        data.mtm_enabled &&
            !(data.qty_invoiced > 0) &&
            !(root.activeFields.order_line && root._isReadonly("order_line"))
    );
}

/**
 * Ask for the measures of a line.
 *
 * @param {Object} dialog - service
 * @param {Object} record - line
 * @param {Object} [options]
 * @param {Function} [options.addLine] - adds a line like another one, to enter several pieces in a row
 * @param {Function} [options.editOptions] - opens the window with the attributes of the product
 * @param {Function} [options.onCancel] - called if the window is closed without saving
 */
export function openMeasures(dialog, record, { addLine, editOptions, onCancel } = {}) {
    const { data } = record;
    const order = record.model.root.data;
    let lastLine = null;
    dialog.add(
        MtmDialog,
        {
            productId: data.product_id?.id,
            order: {
                company_id: order.company_id?.id,
                pricelist_id: order.pricelist_id?.id,
                currency_id: data.currency_id?.id,
                date: serializeDateTime(order.date_order),
                uom_id: data.product_uom_id?.id,
                ptav_ids: data.product_no_variant_attribute_value_ids?.currentIds,
            },
            values: {
                width: data.mtm_width,
                height: data.mtm_height,
                unit: data.mtm_uom,
                extraIds: data.mtm_extra_ids.currentIds,
                reference: data.mtm_reference,
                quantity: data.product_uom_qty,
                // As Odoo does, a price that is not the calculated one was written by hand
                hasManualPrice: Math.abs(data.price_unit - data.technical_price_unit) > 0.005,
            },
            canAddAnother: Boolean(addLine),
            editOptions,
            save: async (values) => {
                const line = lastLine ? await addLine(lastLine) : record;
                await updateLine(line, values);
                lastLine = line;
            },
        },
        {
            onClose: () => {
                if (!lastLine) {
                    onCancel?.();
                }
            },
        }
    );
}

/**
 * Write only what has changed, to keep the description and the price written by hand.
 */
async function updateLine(line, values) {
    const changes = {};
    if (values.hasNewSize) {
        Object.assign(changes, {
            mtm_width: values.width,
            mtm_height: values.height,
            mtm_uom: values.unit,
            mtm_extra_ids: [x2ManyCommands.set(values.extraIds)],
            // The price of the new measures replaces a price written by hand
            technical_price_unit: line.data.price_unit,
        });
    }
    if (values.reference !== (line.data.mtm_reference || "")) {
        changes.mtm_reference = values.reference;
    }
    if (values.quantity !== line.data.product_uom_qty) {
        changes.product_uom_qty = values.quantity;
    }
    if (Object.keys(changes).length) {
        await line.update(changes);
    }
}

/**
 * Measures of a quotation line, with the button to enter or correct them.
 */
export class MtmLineMeasures extends Component {
    static template = "myndaris_made_to_measure.MtmLineMeasures";
    props = useProps({ ...standardFieldProps });

    setup() {
        this.dialog = useService("dialog");
    }

    get measures() {
        return this.props.record.data[this.props.name];
    }

    get canEdit() {
        return canEditMeasures(this.props.record);
    }

    onClick() {
        openMeasures(this.dialog, this.props.record);
    }
}

registry.category("fields").add("mtm_line_measures", { component: MtmLineMeasures, supportedTypes: ["char"] });
