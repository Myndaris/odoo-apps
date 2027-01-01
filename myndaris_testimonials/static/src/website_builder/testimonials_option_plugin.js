import { BaseOptionComponent } from "@html_builder/core/utils";
import { SNIPPET_SPECIFIC } from "@html_builder/utils/option_sequence";
import { Plugin } from "@html_editor/plugin";
import { withSequence } from "@html_editor/utils/resource";
import { registry } from "@web/core/registry";

export class TestimonialsOption extends BaseOptionComponent {
    static template = "myndaris_testimonials.TestimonialsOption";
    static selector = ".s_myndaris_testimonials";
}

export class TestimonialsOptionPlugin extends Plugin {
    static id = "myndarisTestimonialsOption";
    resources = {
        builder_options: [withSequence(SNIPPET_SPECIFIC, TestimonialsOption)],
        // Allow dropping the block in a column or in the footer, next to a text.
        so_content_addition_selector: [".s_myndaris_testimonials"],
    };
}

registry.category("website-plugins").add(TestimonialsOptionPlugin.id, TestimonialsOptionPlugin);
