import { t, useProps } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { registry } from "@web/core/registry";
import { ProductConfiguratorDialog } from "@sale/js/product_configurator_dialog/product_configurator_dialog";
import { Interaction } from "@web/public/interaction";
import { AddToCart } from "@website_sale/interactions/add_to_cart";
import { ProductPage } from "@website_sale/interactions/product_page";
import { canAddMtm, checkMtmForm, readMtmForm, showMtmResult } from "./mtm_form";

export class MtmForm extends Interaction {
    static selector = ".o_mtm_form";
    dynamicContent = {
        ".o_mtm_measure": {
            "t-on-input": this.debounced(this.updatePrice, 400),
        },
        ".o_mtm_extra": { "t-on-change": this.updatePrice },
    };

    updatePrice() {
        checkMtmForm(this.el);
        // The page of the product recalculates the price when its variant changes
        this.el.closest(".js_product").querySelector(".o_wsale_product_page_variants").dispatchEvent(new Event("change"));
    }
}

registry.category("public.interactions").add("myndaris_made_to_measure.mtm_form", MtmForm);

patch(ProductPage.prototype, {
    _getOptionalCombinationInfoParams(product) {
        return { ...super._getOptionalCombinationInfoParams(...arguments), ...readMtmForm(product) };
    },

    async _onChangeCombination(ev, parent, combination) {
        await super._onChangeCombination(...arguments);
        showMtmResult(parent, combination.mtm);
    },
});

patch(AddToCart.prototype, {
    _getOptionalParams(product) {
        return { ...super._getOptionalParams(...arguments), ...readMtmForm(product) };
    },

    async addToCart(ev) {
        if (canAddMtm(ev.currentTarget.closest(".js_product"))) {
            return super.addToCart(...arguments);
        }
    },
});

patch(ProductConfiguratorDialog.prototype, {
    setup() {
        super.setup();
        this.mtmProps = useProps({ mtm: t.object().optional() });
    },

    _getAdditionalRpcParams() {
        const params = super._getAdditionalRpcParams();
        return this.mtmProps?.mtm ? { ...params, mtm: this.mtmProps.mtm } : params;
    },
});
