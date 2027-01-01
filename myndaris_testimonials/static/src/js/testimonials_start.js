import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { TestimonialForm } from "./testimonial_form";
import { TestimonialList, loadTestimonials } from "./testimonial_list";

export class TestimonialsPage extends Interaction {
    static selector = ".o_myndaris_testimonials_page";

    start() {
        const list = new TestimonialList(this.el);
        this.registerCleanup(() => list.destroy());
    }
}

export class TestimonialFormPage extends Interaction {
    static selector = ".o_myndaris_testimonials_form_page:has(.o_myndaris_testimonial_form)";

    start() {
        const form = new TestimonialForm(this.el);
        this.registerCleanup(() => form.destroy());
    }
}

/** The block of the website editor. It asks for the testimonials on every visit, so that it is always up to date. */
export class TestimonialsBlock extends Interaction {
    static selector = ".s_myndaris_testimonials";

    setup() {
        this.slotEl = this.el.querySelector(".o_myndaris_testimonials_slot");
        this.content = null;
    }

    async willStart() {
        try {
            this.content = await this.waitFor(loadTestimonials(this.el));
        } catch {
            // Without the testimonials, the rest of the page still works.
        }
    }

    start() {
        if (!this.slotEl || !this.content) {
            return;
        }
        this.slotEl.replaceChildren(...this.content.childNodes);
        this.list = new TestimonialList(this.slotEl);
        // Its title makes no sense without testimonials. Those who can edit the page always receive a help text.
        this.el.hidden = !this.slotEl.firstElementChild;
    }

    destroy() {
        this.list?.destroy();
        // The editor only saves which testimonials to show, not their content.
        this.slotEl?.replaceChildren();
        this.el.hidden = false;
    }
}

const interactions = registry.category("public.interactions");
interactions.add("myndaris_testimonials.page", TestimonialsPage);
interactions.add("myndaris_testimonials.form", TestimonialFormPage);
interactions.add("myndaris_testimonials.block", TestimonialsBlock);
