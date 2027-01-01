import { registry } from "@web/core/registry";
import { TestimonialsBlock } from "./testimonials_start";

/** The website editor shows the block as the visitors see it. */
registry.category("public.interactions.edit").add("myndaris_testimonials.block", {
    Interaction: TestimonialsBlock,
});
