import { patch } from '@web/core/utils/patch';
import { replacePriceTiers, updatePriceTiers } from '@myndaris_price_tiers/js/price_tiers';
import { WebsiteSale } from '@website_sale/interactions/website_sale';

patch(WebsiteSale.prototype, {
    /**
     * Asks for the quantity prices together with the price of the variant.
     *
     * @override
     */
    _getOptionalCombinationInfoParam(product) {
        const params = super._getOptionalCombinationInfoParam(...arguments);
        if (product.querySelector('.o_myndaris_pt')) {
            params.myndaris_price_tiers = true;
        }
        return params;
    },

    /**
     * @override
     */
    _onChangeCombination(ev, parent, combination) {
        super._onChangeCombination(...arguments);
        const container = parent.querySelector('.o_myndaris_pt');
        if (container && 'myndaris_price_tiers' in combination) {
            replacePriceTiers(container, combination.myndaris_price_tiers);
            // The stock can change the quantity a moment later.
            this.waitForTimeout(() => updatePriceTiers(container), 0);
        }
    },
});
