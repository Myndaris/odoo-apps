import { registry } from '@web/core/registry';
import { Interaction } from '@web/public/interaction';
import { choosePriceTier, followQuantity } from '@myndaris_price_tiers/js/price_tiers';

export class PriceTiers extends Interaction {
    static selector = '.o_myndaris_pt';
    dynamicContent = {
        _root: { 't-on-click': (ev) => choosePriceTier(this.el, ev.target) },
    };

    start() {
        this.registerCleanup(followQuantity(this.el));
    }
}

registry.category('public.interactions').add('myndaris_price_tiers.price_tiers', PriceTiers);
