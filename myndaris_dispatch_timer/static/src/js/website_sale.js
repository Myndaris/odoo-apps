/** @odoo-module **/

import { replaceDispatchMessage } from '@myndaris_dispatch_timer/js/dispatch_timer';
import { WebsiteSale } from '@website_sale/js/website_sale';

WebsiteSale.include({
    /**
     * Asks for the dispatch message together with the price of the variant.
     *
     * @override
     */
    _getOptionalCombinationInfoParam($product) {
        const params = this._super(...arguments);
        if ($product.find('.o_myndaris_dt_slot').length) {
            params.myndaris_dispatch = true;
        }
        return params;
    },

    /**
     * @override
     */
    _onChangeCombination(ev, $parent, combination) {
        this._super(...arguments);
        const slot = $parent[0]?.querySelector('.o_myndaris_dt_slot');
        if (slot && 'myndaris_dispatch' in combination) {
            replaceDispatchMessage(slot, combination.myndaris_dispatch);
        }
    },
});
