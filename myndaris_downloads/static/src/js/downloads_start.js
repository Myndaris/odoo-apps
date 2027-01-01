import publicWidget from "@web/legacy/js/public/public_widget";
import { loadDownloads } from "./downloads_block";
import { DownloadsSearch } from "./downloads_search";

publicWidget.registry.MyndarisDownloadsPage = publicWidget.Widget.extend({
    selector: ".o_myndaris_downloads_page",

    /**
     * @override
     */
    start() {
        this.search = new DownloadsSearch(this.el);
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        this.search?.destroy();
        this._super(...arguments);
    },
});

/** The block of the website editor. It asks for the documents on every visit, so that it is always up to date. */
publicWidget.registry.MyndarisDownloadsBlock = publicWidget.Widget.extend({
    selector: ".s_myndaris_downloads",
    disabledInEditableMode: false,

    /**
     * @override
     */
    async willStart() {
        await this._super(...arguments);
        try {
            this.content = await loadDownloads(this.el);
        } catch {
            // Without the documents, the rest of the page still works.
        }
    },
    /**
     * @override
     */
    start() {
        this.slotEl = this.el.querySelector(".o_myndaris_downloads_slot");
        if (this.slotEl && this.content) {
            this._changeContent(() => {
                this.slotEl.replaceChildren(...this.content.childNodes);
                // Its title makes no sense without documents. Those who can edit the page always receive a help text.
                this.el.hidden = !this.slotEl.firstElementChild;
            });
        }
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        this._changeContent(() => {
            // The editor only saves which documents to show, not their content.
            this.slotEl?.replaceChildren();
            this.el.hidden = false;
        });
        this._super(...arguments);
    },

    //--------------------------------------------------------------------------
    // Private
    //--------------------------------------------------------------------------

    /**
     * Change the block without adding a step to the history of the editor.
     *
     * @private
     * @param {Function} change
     */
    _changeContent(change) {
        this.options.wysiwyg?.odooEditor.observerUnactive("myndaris_downloads");
        change();
        this.options.wysiwyg?.odooEditor.observerActive("myndaris_downloads");
    },
});
