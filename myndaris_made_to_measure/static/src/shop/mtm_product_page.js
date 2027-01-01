import { patch } from "@web/core/utils/patch";
import { registry } from "@web/core/registry";
import { ProductConfiguratorDialog } from "@sale/js/product_configurator_dialog/product_configurator_dialog";
import { Interaction } from "@web/public/interaction";
import { WebsiteSale } from "@website_sale/interactions/website_sale";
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
        this.el.closest(".js_product").querySelector("ul[data-attribute-exclusions]").dispatchEvent(new Event("change"));
    }
}

registry.category("public.interactions").add("myndaris_made_to_measure.mtm_form", MtmForm);

patch(WebsiteSale.prototype, {
    _getOptionalCombinationInfoParam(product) {
        return { ...super._getOptionalCombinationInfoParam(...arguments), ...readMtmForm(product) };
    },

    _onChangeCombination(ev, parent, combination) {
        super._onChangeCombination(...arguments);
        showMtmResult(parent, combination.mtm);
    },

    _updateRootProduct(form) {
        super._updateRootProduct(...arguments);
        Object.assign(this.rootProduct, readMtmForm(form.closest(".js_product") ?? form));
    },

    async onClickAdd(ev) {
        if (canAddMtm(ev.currentTarget.closest(".js_product"))) {
            return super.onClickAdd(...arguments);
        }
    },
});

patch(ProductConfiguratorDialog, {
    props: {
        ...ProductConfiguratorDialog.props,
        mtm: { type: Object, optional: true },
    },
});

patch(ProductConfiguratorDialog.prototype, {
    _getAdditionalRpcParams() {
        const params = super._getAdditionalRpcParams();
        return this.props.mtm ? { ...params, mtm: this.props.mtm } : params;
    },
});
