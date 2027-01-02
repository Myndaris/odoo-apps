import { patch } from '@web/core/utils/patch';
import { replaceDispatchMessage } from '@myndaris_dispatch_timer/js/dispatch_timer';
import { ProductPage } from '@website_sale/interactions/product_page';

patch(ProductPage.prototype, {
    /**
     * Asks for the dispatch message together with the price of the variant.
     *
     * @override
     */
    _getOptionalCombinationInfoParams(product) {
        const params = super._getOptionalCombinationInfoParams(...arguments);
        if (product.querySelector('.o_myndaris_dt_slot')) {
            params.myndaris_dispatch = true;
        }
        return params;
    },

    /**
     * @override
     */
    async _onChangeCombination(ev, parent, combination) {
        const result = super._onChangeCombination(...arguments);
        const slot = parent.querySelector('.o_myndaris_dt_slot');
        if (slot && 'myndaris_dispatch' in combination) {
            replaceDispatchMessage(slot, combination.myndaris_dispatch);
        }
        await result;
    },
});
