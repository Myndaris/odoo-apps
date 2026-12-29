import { Plugin } from "@html_editor/plugin";
import { registry } from "@web/core/registry";

export class BusinessHoursOptionPlugin extends Plugin {
    static id = "myndarisBusinessHoursOption";
    resources = {
        // Allow dropping the block in a column or in the footer, next to a text.
        so_content_addition_selectors: [".s_myndaris_business_hours"],
    };
}

registry
    .category("website-plugins")
    .add(BusinessHoursOptionPlugin.id, BusinessHoursOptionPlugin);
