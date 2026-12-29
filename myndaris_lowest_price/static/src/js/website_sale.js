/** @odoo-module **/

import { WebsiteSale } from '@website_sale/js/website_sale';

WebsiteSale.include({
    /**
     * Updates the lowest price before the reduction when another variant is chosen.
     *
     * @override
     */
    _onChangeCombination(ev, $parent, combination) {
        this._super(...arguments);
        const lowestPriceEl = $parent[0]?.querySelector('.product_price .o_myndaris_lowest_price');
        if (lowestPriceEl) {
            const text = combination.myndaris_lowest_price || '';
            lowestPriceEl.textContent = text;
            lowestPriceEl.classList.toggle('d-none', !text);
        }
    },
});
