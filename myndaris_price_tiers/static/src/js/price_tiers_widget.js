/** @odoo-module **/

import publicWidget from '@web/legacy/js/public/public_widget';
import { choosePriceTier, followQuantity } from '@myndaris_price_tiers/js/price_tiers';

publicWidget.registry.MyndarisPriceTiers = publicWidget.Widget.extend({
    selector: '.o_myndaris_pt',
    events: {
        'click': '_onClick',
    },

    /**
     * @override
     */
    start() {
        this.stopFollowing = followQuantity(this.el);
        return this._super(...arguments);
    },

    /**
     * @override
     */
    destroy() {
        this.stopFollowing?.();
        this._super(...arguments);
    },

    _onClick(ev) {
        choosePriceTier(this.el, ev.target);
    },
});
