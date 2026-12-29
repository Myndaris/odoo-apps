/** @odoo-module **/

import publicWidget from "@web/legacy/js/public/public_widget";
import { Component } from "@odoo/owl";

/**
 * Tells screen readers the new text of the free shipping bar when the cart changes. The bar itself
 * is rendered by the server together with the lines of the cart.
 */
publicWidget.registry.MyndarisFreeShippingStatus = publicWidget.Widget.extend({
    selector: ".o_myndaris_free_shipping_status",

    /**
     * @override
     */
    start() {
        this.currentText = this._getText();
        this.onCartChanged = this._onCartChanged.bind(this);
        Component.env.bus.addEventListener("cart_amount_changed", this.onCartChanged);
        return this._super(...arguments);
    },

    /**
     * @override
     */
    destroy() {
        Component.env.bus.removeEventListener("cart_amount_changed", this.onCartChanged);
        this._super(...arguments);
    },

    /**
     * @private
     * @returns {string}
     */
    _getText() {
        const textEl = document.querySelector(".o_myndaris_free_shipping_text");
        return textEl ? textEl.textContent.replace(/\s+/g, " ").trim() : "";
    },

    /**
     * @private
     */
    _onCartChanged() {
        const text = this._getText();
        if (text !== this.currentText) {
            this.currentText = text;
            this.el.textContent = text;
        }
    },
});
