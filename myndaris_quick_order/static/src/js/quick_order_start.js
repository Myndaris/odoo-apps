import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { QuickOrderForm } from "./quick_order_form";

export class QuickOrderPage extends Interaction {
    static selector = ".o_myndaris_quick_order";

    start() {
        const form = new QuickOrderForm(this.el);
        this.registerCleanup(() => form.destroy());
    }
}

registry.category("public.interactions").add("myndaris_quick_order.page", QuickOrderPage);
