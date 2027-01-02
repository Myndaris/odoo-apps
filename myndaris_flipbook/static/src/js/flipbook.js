import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { FlipbookViewer } from "./flipbook_viewer";

/** The flipbook of its own page. */
export class FlipbookPage extends Interaction {
    static selector = ".o_myndaris_flipbook_page .o_myndaris_flipbook";

    start() {
        this.viewer = new FlipbookViewer(this.el, { isPage: true });
        this.viewer.start();
    }

    destroy() {
        this.viewer?.destroy();
    }
}

/** The block of the website editor. It asks for the flipbook on every visit, so that it is always up to date. */
export class FlipbookBlock extends Interaction {
    static selector = ".s_myndaris_flipbook";

    setup() {
        this.slotEl = this.el.querySelector(".o_myndaris_flipbook_slot");
        this.content = null;
    }

    get isEditing() {
        return false;
    }

    async willStart() {
        const { flipbookId = "", design = "" } = this.el.dataset;
        try {
            const response = await this.waitFor(
                fetch(`/flipbook/block?${new URLSearchParams({ flipbook: flipbookId, design })}`)
            );
            if (response.ok) {
                const templateEl = document.createElement("template");
                // Rendered and escaped by the server.
                templateEl.innerHTML = await this.waitFor(response.text());
                this.content = templateEl.content;
            }
        } catch {
            // Without the flipbook, the rest of the page still works.
        }
    }

    start() {
        if (!this.slotEl || !this.content) {
            return;
        }
        this.slotEl.replaceChildren(...this.content.childNodes);
        // Once per page, also when it has several books.
        if (document.querySelectorAll(".o_myndaris_flipbook_credit").length > 1) {
            this.slotEl.querySelector(".o_myndaris_flipbook_credit")?.remove();
        }
        // The visitors see nothing if the flipbook is not published. Those who edit the page receive a help text.
        this.el.hidden = !this.slotEl.firstElementChild;
        const viewerEl = this.slotEl.querySelector(".o_myndaris_flipbook");
        if (viewerEl && !this.isEditing) {
            this.viewer = new FlipbookViewer(viewerEl);
            this.viewer.start();
        }
    }

    destroy() {
        this.viewer?.destroy();
        // The editor only saves which flipbook to show, not its content.
        this.slotEl?.replaceChildren();
        this.el.hidden = false;
    }
}

const interactions = registry.category("public.interactions");
interactions.add("myndaris_flipbook.page", FlipbookPage);
interactions.add("myndaris_flipbook.block", FlipbookBlock);
