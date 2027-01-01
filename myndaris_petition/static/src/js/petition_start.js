import publicWidget from "@web/legacy/js/public/public_widget";
import { PetitionPage } from "@myndaris_petition/js/petition_page";

publicWidget.registry.MyndarisPetition = publicWidget.Widget.extend({
    selector: ".o_myndaris_petition",

    start() {
        this.page = new PetitionPage(this.el);
        return this._super(...arguments);
    },

    destroy() {
        this.page?.destroy();
        this._super(...arguments);
    },
});
