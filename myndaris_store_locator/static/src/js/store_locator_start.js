import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { StoreLocator } from "@myndaris_store_locator/js/store_locator";

export class StoreLocatorInteraction extends Interaction {
    static selector = ".o_myndaris_stores";

    start() {
        const locator = new StoreLocator(this.el);
        this.registerCleanup(() => locator.destroy());
    }
}

registry
    .category("public.interactions")
    .add("myndaris_store_locator.store_locator", StoreLocatorInteraction);
