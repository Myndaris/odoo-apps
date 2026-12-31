import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { PollWidget } from "./poll_widget";

export class Poll extends Interaction {
    static selector = ".o_myndaris_poll";

    setup() {
        this.widget = new PollWidget(this.el, { isEditing: this.isEditing });
    }

    get isEditing() {
        return false;
    }

    async willStart() {
        await this.waitFor(this.widget.load());
    }

    start() {
        this.widget.start();
    }

    destroy() {
        this.widget.destroy();
    }
}

registry.category("public.interactions").add("myndaris_poll.poll", Poll);
