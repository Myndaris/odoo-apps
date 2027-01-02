import { BuilderAction } from "@html_builder/core/builder_action";
import { BaseOptionComponent } from "@html_builder/core/utils";
import { SNIPPET_SPECIFIC } from "@html_builder/utils/option_sequence";
import { Plugin } from "@html_editor/plugin";
import { withSequence } from "@html_editor/utils/resource";
import { registry } from "@web/core/registry";

/** The flipbooks that can be shown on the website being edited. */
function getFlipbookDomain(services) {
    return [["website_id", "in", [false, services.website.currentWebsite.id]]];
}

export class FlipbookOption extends BaseOptionComponent {
    static template = "myndaris_flipbook.FlipbookOption";
    static selector = ".s_myndaris_flipbook";

    setup() {
        super.setup();
        this.domain = getFlipbookDomain(this.services);
    }
}

export class FlipbookSelectAction extends BuilderAction {
    static id = "myndarisFlipbookSelect";
    apply({ editingElement, value }) {
        editingElement.dataset.flipbookId = JSON.parse(value).id;
    }
    getValue({ editingElement }) {
        const id = parseInt(editingElement.dataset.flipbookId);
        return id ? JSON.stringify({ id }) : undefined;
    }
}

export class FlipbookOptionPlugin extends Plugin {
    static id = "myndarisFlipbookOption";
    resources = {
        builder_options: [withSequence(SNIPPET_SPECIFIC, FlipbookOption)],
        builder_actions: { FlipbookSelectAction },
        on_snippet_dropped_handlers: this.onSnippetDropped.bind(this),
        // Allow dropping the block in a column, next to a text.
        so_content_addition_selector: [".s_myndaris_flipbook"],
    };

    /** Show the newest flipbook, so that the block is useful from the beginning. */
    async onSnippetDropped({ snippetEl }) {
        if (!snippetEl.matches(".s_myndaris_flipbook") || snippetEl.dataset.flipbookId) {
            return;
        }
        const [flipbook] = await this.services.orm.searchRead(
            "myndaris.flipbook",
            [...getFlipbookDomain(this.services), ["is_published", "=", true]],
            ["id"],
            { limit: 1, order: "id desc" }
        );
        if (flipbook && !this.isDestroyed) {
            snippetEl.dataset.flipbookId = flipbook.id;
        }
    }
}

registry.category("website-plugins").add(FlipbookOptionPlugin.id, FlipbookOptionPlugin);
