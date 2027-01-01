import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { loadDownloads } from "./downloads_block";
import { DownloadsSearch } from "./downloads_search";

export class DownloadsPage extends Interaction {
    static selector = ".o_myndaris_downloads_page";

    start() {
        const search = new DownloadsSearch(this.el);
        this.registerCleanup(() => search.destroy());
    }
}

/** The block of the website editor. It asks for the documents on every visit, so that it is always up to date. */
export class DownloadsBlock extends Interaction {
    static selector = ".s_myndaris_downloads";

    setup() {
        this.slotEl = this.el.querySelector(".o_myndaris_downloads_slot");
        this.content = null;
    }

    async willStart() {
        try {
            this.content = await this.waitFor(loadDownloads(this.el));
        } catch {
            // Without the documents, the rest of the page still works.
        }
    }

    start() {
        if (!this.slotEl || !this.content) {
            return;
        }
        this.slotEl.replaceChildren(...this.content.childNodes);
        // Its title makes no sense without documents. Those who can edit the page always receive a help text.
        this.el.hidden = !this.slotEl.firstElementChild;
    }

    destroy() {
        // The editor only saves which documents to show, not their content.
        this.slotEl?.replaceChildren();
        this.el.hidden = false;
    }
}

const interactions = registry.category("public.interactions");
interactions.add("myndaris_downloads.page", DownloadsPage);
interactions.add("myndaris_downloads.block", DownloadsBlock);
