import { registry } from "@web/core/registry";
import { FlipbookBlock } from "./flipbook";

/** In the website editor, the block shows the cover of the book without opening it. */
const FlipbookBlockEdit = (I) =>
    class extends I {
        get isEditing() {
            return true;
        }
    };

registry.category("public.interactions.edit").add("myndaris_flipbook.block", {
    Interaction: FlipbookBlock,
    mixin: FlipbookBlockEdit,
});
