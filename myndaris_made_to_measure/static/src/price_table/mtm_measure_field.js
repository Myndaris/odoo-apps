import { registry } from "@web/core/registry";
import { FloatField, floatField } from "@web/views/fields/float/float_field";
import { formatFloat } from "@web/views/fields/formatters";

/**
 * Measure without useless zeros: 40 or 2.35.
 */
export class MtmMeasureField extends FloatField {
    get formattedValue() {
        return formatFloat(this.value, { digits: [16, 4], trailingZeros: false });
    }
}

registry.category("fields").add("mtm_measure", { ...floatField, component: MtmMeasureField });
