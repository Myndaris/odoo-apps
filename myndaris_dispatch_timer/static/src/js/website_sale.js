import { patch } from '@web/core/utils/patch';
import { replaceDispatchMessage } from '@myndaris_dispatch_timer/js/dispatch_timer';
import { WebsiteSale } from '@website_sale/interactions/website_sale';

patch(WebsiteSale.prototype, {
    /**
     * Asks for the dispatch message together with the price of the variant.
     *
     * @override
     */
    _getOptionalCombinationInfoParam(product) {
        const params = super._getOptionalCombinationInfoParam(...arguments);
        if (product.querySelector('.o_myndaris_dt_slot')) {
            params.myndaris_dispatch = true;
        }
        return params;
    },

    /**
     * @override
     */
    _onChangeCombination(ev, parent, combination) {
        super._onChangeCombination(...arguments);
        const slot = parent.querySelector('.o_myndaris_dt_slot');
        if (slot && 'myndaris_dispatch' in combination) {
            replaceDispatchMessage(slot, combination.myndaris_dispatch);
        }
    },
});
