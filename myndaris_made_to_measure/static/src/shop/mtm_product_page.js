import { patch } from "@web/core/utils/patch";
import { debounce } from "@web/core/utils/timing";
import publicWidget from "@web/legacy/js/public/public_widget";
import { ProductConfiguratorDialog } from "@sale/js/product_configurator_dialog/product_configurator_dialog";
import { WebsiteSale } from "@website_sale/js/website_sale";
import { canAddMtm, checkMtmForm, readMtmForm, showMtmResult } from "./mtm_form";

publicWidget.registry.MyndarisMtmForm = publicWidget.Widget.extend({
    selector: ".o_mtm_form",
    events: {
        "input .o_mtm_measure": "_onMeasureInput",
        "change .o_mtm_extra": "_updatePrice",
        "keydown input": "_onKeydown",
    },

    init() {
        this._super(...arguments);
        this._onMeasureInput = debounce(this._updatePrice.bind(this), 400);
    },

    destroy() {
        this._onMeasureInput.cancel();
        this._super(...arguments);
    },

    _updatePrice() {
        checkMtmForm(this.el);
        // The page of the product recalculates the price when its variant changes
        this.el
            .closest(".js_product")
            .querySelector("[data-attribute_exclusions]")
            .dispatchEvent(new Event("change", { bubbles: true }));
    },

    /** The measures are inside the form of the product: Enter must not send it without checking them. */
    _onKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
        }
    },
});

WebsiteSale.include({
    _getOptionalCombinationInfoParam($product) {
        return { ...this._super(...arguments), ...readMtmForm($product[0]) };
    },

    _onChangeCombination(ev, $parent, combination) {
        const result = this._super(...arguments);
        showMtmResult($parent[0], combination.mtm);
        return result;
    },

    _updateRootProduct($form) {
        this._super(...arguments);
        const { mtm } = readMtmForm($form[0]);
        if (mtm) {
            this.rootProduct.mtm = JSON.stringify(mtm);
        }
    },

    _onClickAdd(ev) {
        if (!canAddMtm(ev.currentTarget.closest(".js_product"))) {
            ev.preventDefault();
            return Promise.resolve();
        }
        return this._super(...arguments);
    },

    _getAdditionalRpcParams() {
        const params = this._super(...arguments);
        return this.rootProduct?.mtm ? { ...params, mtm: this.rootProduct.mtm } : params;
    },

    _getAdditionalDialogProps() {
        const props = this._super(...arguments);
        return this.rootProduct?.mtm ? { ...props, mtm: this.rootProduct.mtm } : props;
    },
});

patch(ProductConfiguratorDialog, {
    props: {
        ...ProductConfiguratorDialog.props,
        mtm: { type: String, optional: true },
    },
});

patch(ProductConfiguratorDialog.prototype, {
    _getAdditionalRpcParams() {
        const params = super._getAdditionalRpcParams();
        return this.props.mtm ? { ...params, mtm: this.props.mtm } : params;
    },
});
