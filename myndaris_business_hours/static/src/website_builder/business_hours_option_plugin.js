import { BaseOptionComponent } from "@html_builder/core/utils";
import { SNIPPET_SPECIFIC } from "@html_builder/utils/option_sequence";
import { Plugin } from "@html_editor/plugin";
import { withSequence } from "@html_editor/utils/resource";
import { registry } from "@web/core/registry";

export class BusinessHoursOption extends BaseOptionComponent {
    static template = "myndaris_business_hours.BusinessHoursOption";
    static selector = ".s_myndaris_business_hours";
}

export class BusinessHoursOptionPlugin extends Plugin {
    static id = "myndarisBusinessHoursOption";
    resources = {
        builder_options: [withSequence(SNIPPET_SPECIFIC, BusinessHoursOption)],
        // Allow dropping the block in a column or in the footer, next to a text.
        so_content_addition_selector: [".s_myndaris_business_hours"],
    };
}

registry
    .category("website-plugins")
    .add(BusinessHoursOptionPlugin.id, BusinessHoursOptionPlugin);
