import { patch } from '@web/core/utils/patch';
import { WebsiteSale } from '@website_sale/interactions/website_sale';

patch(WebsiteSale.prototype, {
    /**
     * Updates the lowest price before the reduction when another variant or unit is chosen.
     *
     * @override
     */
    _onChangeCombination(ev, parent, combination) {
        super._onChangeCombination(...arguments);
        const lowestPriceEl = parent.querySelector('[name="myndaris_lowest_price"]');
        if (lowestPriceEl) {
            const text = combination.myndaris_lowest_price || '';
            lowestPriceEl.textContent = text;
            lowestPriceEl.classList.toggle('d-none', !text);
        }
    },
});
