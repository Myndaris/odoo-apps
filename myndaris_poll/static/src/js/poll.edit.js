import { registry } from "@web/core/registry";
import { Poll } from "./poll";

/**
 * In the website editor the poll is only shown: nobody can vote there.
 */
const PollEdit = (I) =>
    class extends I {
        get isEditing() {
            return true;
        }
    };

registry.category("public.interactions.edit").add("myndaris_poll.poll", {
    Interaction: Poll,
    mixin: PollEdit,
});
