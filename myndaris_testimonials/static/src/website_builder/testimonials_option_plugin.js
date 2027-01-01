import { Plugin } from "@html_editor/plugin";
import { registry } from "@web/core/registry";

export class TestimonialsOptionPlugin extends Plugin {
    static id = "myndarisTestimonialsOption";
    resources = {
        // Allow dropping the block in a column or in the footer, next to a text.
        so_content_addition_selectors: [".s_myndaris_testimonials"],
    };
}

registry.category("website-plugins").add(TestimonialsOptionPlugin.id, TestimonialsOptionPlugin);
