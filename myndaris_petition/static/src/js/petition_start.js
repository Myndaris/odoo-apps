import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { PetitionPage } from "@myndaris_petition/js/petition_page";

export class PetitionInteraction extends Interaction {
    static selector = ".o_myndaris_petition";

    start() {
        const page = new PetitionPage(this.el);
        this.registerCleanup(() => page.destroy());
    }
}

registry.category("public.interactions").add("myndaris_petition.petition", PetitionInteraction);
