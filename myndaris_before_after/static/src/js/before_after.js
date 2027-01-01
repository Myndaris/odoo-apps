import publicWidget from "@web/legacy/js/public/public_widget";
import { BeforeAfterSlider } from "./slider";

publicWidget.registry.MyndarisBeforeAfter = publicWidget.Widget.extend({
    selector: ".s_myndaris_before_after",

    /**
     * @override
     */
    start() {
        this.slider = new BeforeAfterSlider(this.el);
        this.slider.mount();
        return this._super(...arguments);
    },

    /**
     * @override
     */
    destroy() {
        this.slider?.destroy();
        this._super(...arguments);
    },
});
