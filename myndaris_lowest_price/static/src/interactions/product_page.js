import { patch } from '@web/core/utils/patch';
import { ProductPage } from '@website_sale/interactions/product_page';

patch(ProductPage.prototype, {
    /**
     * Updates the lowest price before the reduction when another variant or unit is chosen.
     *
     * The original method changes the price first and may wait for the stock afterwards: the text
     * changes with the price, without waiting.
     *
     * @override
     */
    _onChangeCombination(ev, parent, combination) {
        const result = super._onChangeCombination(...arguments);
        const lowestPriceEl = parent.querySelector('[name="myndaris_lowest_price"]');
        if (lowestPriceEl) {
            const text = combination.myndaris_lowest_price || '';
            lowestPriceEl.textContent = text;
            lowestPriceEl.classList.toggle('d-none', !text);
        }
        return result;
    },
});
