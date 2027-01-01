import { registry } from "@web/core/registry";
import { BooleanToggleField, booleanToggleField } from "@web/views/fields/boolean_toggle/boolean_toggle_field";

export const RELOAD_FIGURES = "MYNDARIS_EMAIL_CONTROL:RELOAD_FIGURES";

/** Switch that works with one click, also in a list that is not being edited, and refreshes the figures above it. */
export class EmailSwitchField extends BooleanToggleField {
    async onChange(newValue) {
        await super.onChange(newValue);
        this.env.bus.trigger(RELOAD_FIGURES);
    }
}

registry.category("fields").add("myndaris_email_switch", { ...booleanToggleField, component: EmailSwitchField });
