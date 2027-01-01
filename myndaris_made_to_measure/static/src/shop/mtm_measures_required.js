import { patch } from "@web/core/utils/patch";
import { redirect } from "@web/core/utils/urls";
import { CartService } from "@website_sale/js/cart_service";

/**
 * A made-to-measure product can also be added from a button on any page or from the wishlist. The server refuses it
 * without its measures, and here the visitor goes to the page where they are entered.
 */
patch(CartService.prototype, {
    setup() {
        const service = super.setup(...arguments);
        const { rpc } = this;
        this.rpc = async (...args) => {
            try {
                return await rpc(...args);
            } catch (error) {
                const url = error.data?.context?.mtm_url;
                if (url) {
                    redirect(url);
                }
                throw error;
            }
        };
        return service;
    },
});
