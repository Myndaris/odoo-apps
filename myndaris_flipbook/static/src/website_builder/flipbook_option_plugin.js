import { BaseOptionComponent } from "@html_builder/core/base_option_component";
import { BuilderAction } from "@html_builder/core/builder_action";
import { Plugin } from "@html_editor/plugin";
import { registry } from "@web/core/registry";

/** The flipbooks that can be shown on the website being edited. */
function getFlipbookDomain(services) {
    return [["website_id", "in", [false, services.website.currentWebsite.id]]];
}

export class FlipbookOption extends BaseOptionComponent {
    static id = "myndaris_flipbook_option";
    static template = "myndaris_flipbook.FlipbookOption";

    setup() {
        super.setup();
        this.domain = getFlipbookDomain(this.services);
    }
}

registry.category("website-options").add(FlipbookOption.id, FlipbookOption);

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
        builder_actions: { FlipbookSelectAction },
        on_snippet_dropped_handlers: this.onSnippetDropped.bind(this),
        // Allow dropping the block in a column, next to a text.
        so_content_addition_selectors: [".s_myndaris_flipbook"],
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
