import { registry } from '@web/core/registry';
import { Interaction } from '@web/public/interaction';

/**
 * Tells screen readers the new text of the free shipping bar when the cart changes. The bar itself
 * is rendered by the server together with the lines of the cart.
 *
 * The element is outside of `#shop_cart` because `website_sale` restarts all the interactions inside
 * it after every change, and the previous text would be lost. The lines are observed because not all
 * the changes trigger an event (e.g. the quick reorder does not).
 */
export class FreeShippingStatus extends Interaction {
    static selector = '.o_myndaris_free_shipping_status';

    setup() {
        this.currentText = this.getText();
    }

    start() {
        const cartEl = document.getElementById('shop_cart');
        if (!cartEl) {
            return;
        }
        const observer = new MutationObserver(this.announceText.bind(this));
        observer.observe(cartEl, { childList: true });
        this.registerCleanup(() => observer.disconnect());
    }

    /**
     * @returns {string}
     */
    getText() {
        const textEl = document.querySelector('.o_myndaris_free_shipping_text');
        return textEl ? textEl.textContent.replace(/\s+/g, ' ').trim() : '';
    }

    announceText() {
        const text = this.getText();
        if (text !== this.currentText) {
            this.currentText = text;
            this.el.textContent = text;
        }
    }
}

registry
    .category('public.interactions')
    .add('myndaris_free_shipping_bar.free_shipping_status', FreeShippingStatus);
