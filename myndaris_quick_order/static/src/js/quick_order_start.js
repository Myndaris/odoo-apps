import publicWidget from "@web/legacy/js/public/public_widget";
import { QuickOrderForm } from "./quick_order_form";

publicWidget.registry.MyndarisQuickOrderPage = publicWidget.Widget.extend({
    selector: ".o_myndaris_quick_order",

    /**
     * @override
     */
    start() {
        this.form = new QuickOrderForm(this.el);
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        this.form?.destroy();
        this._super(...arguments);
    },
});
