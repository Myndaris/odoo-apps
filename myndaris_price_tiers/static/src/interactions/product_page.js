import { patch } from '@web/core/utils/patch';
import { replacePriceTiers, updatePriceTiers } from '@myndaris_price_tiers/js/price_tiers';
import { ProductPage } from '@website_sale/interactions/product_page';

patch(ProductPage.prototype, {
    /**
     * Asks for the quantity prices together with the price of the variant.
     *
     * @override
     */
    _getOptionalCombinationInfoParams(product) {
        const params = super._getOptionalCombinationInfoParams(...arguments);
        if (product.querySelector('.o_myndaris_pt')) {
            params.myndaris_price_tiers = true;
        }
        return params;
    },

    /**
     * @override
     */
    async _onChangeCombination(ev, parent, combination) {
        const result = super._onChangeCombination(...arguments);
        const container = parent.querySelector('.o_myndaris_pt');
        if (container && 'myndaris_price_tiers' in combination) {
            replacePriceTiers(container, combination.myndaris_price_tiers);
        }
        // The stock can change the quantity a moment later.
        await result;
        if (container) {
            updatePriceTiers(container);
        }
    },
});
