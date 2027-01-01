/** @odoo-module **/

import { replacePriceTiers, updatePriceTiers } from '@myndaris_price_tiers/js/price_tiers';
import { WebsiteSale } from '@website_sale/js/website_sale';

WebsiteSale.include({
    /**
     * Asks for the quantity prices together with the price of the variant.
     *
     * @override
     */
    _getOptionalCombinationInfoParam($product) {
        const params = this._super(...arguments);
        if ($product.find('.o_myndaris_pt').length) {
            params.myndaris_price_tiers = true;
        }
        return params;
    },

    /**
     * @override
     */
    _onChangeCombination(ev, $parent, combination) {
        this._super(...arguments);
        const container = $parent[0]?.querySelector('.o_myndaris_pt');
        if (container && 'myndaris_price_tiers' in combination) {
            replacePriceTiers(container, combination.myndaris_price_tiers);
            // The stock can change the quantity a moment later.
            setTimeout(() => updatePriceTiers(container));
        }
    },
});
