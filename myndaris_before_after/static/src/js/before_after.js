import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { BeforeAfterSlider } from "./slider";

export class BeforeAfter extends Interaction {
    static selector = ".s_myndaris_before_after";

    start() {
        this.slider = new BeforeAfterSlider(this.el);
        this.slider.mount();
    }

    destroy() {
        this.slider?.destroy();
    }
}

registry.category("public.interactions").add("myndaris_before_after.before_after", BeforeAfter);
