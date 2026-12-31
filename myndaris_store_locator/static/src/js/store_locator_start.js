import publicWidget from "@web/legacy/js/public/public_widget";
import { StoreLocator } from "@myndaris_store_locator/js/store_locator";

publicWidget.registry.MyndarisStoreLocator = publicWidget.Widget.extend({
    selector: ".o_myndaris_stores",

    start() {
        this.locator = new StoreLocator(this.el);
        return this._super(...arguments);
    },

    destroy() {
        this.locator?.destroy();
        this._super(...arguments);
    },
});

export default publicWidget.registry.MyndarisStoreLocator;
