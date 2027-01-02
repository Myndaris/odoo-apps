import publicWidget from "@web/legacy/js/public/public_widget";
import { FlipbookViewer } from "./flipbook_viewer";

/** The flipbook of its own page. */
publicWidget.registry.MyndarisFlipbookPage = publicWidget.Widget.extend({
    selector: ".o_myndaris_flipbook_page .o_myndaris_flipbook",

    /**
     * @override
     */
    start() {
        this.viewer = new FlipbookViewer(this.el, { isPage: true });
        this.viewer.start();
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        this.viewer?.destroy();
        this._super(...arguments);
    },
});

/** The block of the website editor. It asks for the flipbook on every visit, so that it is always up to date. */
publicWidget.registry.MyndarisFlipbookBlock = publicWidget.Widget.extend({
    selector: ".s_myndaris_flipbook",
    disabledInEditableMode: false,

    /**
     * @override
     */
    async willStart() {
        await this._super(...arguments);
        const { flipbookId = "", design = "" } = this.el.dataset;
        try {
            const response = await fetch(
                `/flipbook/block?${new URLSearchParams({ flipbook: flipbookId, design })}`
            );
            if (response.ok) {
                const templateEl = document.createElement("template");
                // Rendered and escaped by the server.
                templateEl.innerHTML = await response.text();
                this.content = templateEl.content;
            }
        } catch {
            // Without the flipbook, the rest of the page still works.
        }
    },
    /**
     * @override
     */
    start() {
        this.slotEl = this.el.querySelector(".o_myndaris_flipbook_slot");
        if (this.slotEl && this.content) {
            this._changeContent(() => {
                this.slotEl.replaceChildren(...this.content.childNodes);
                // Once per page, also when it has several books.
                if (document.querySelectorAll(".o_myndaris_flipbook_credit").length > 1) {
                    this.slotEl.querySelector(".o_myndaris_flipbook_credit")?.remove();
                }
                // The visitors see nothing if the flipbook is not published. Those who edit the page receive a help
                // text.
                this.el.hidden = !this.slotEl.firstElementChild;
            });
            const viewerEl = this.slotEl.querySelector(".o_myndaris_flipbook");
            // In the website editor, the block shows the cover of the book without opening it.
            if (viewerEl && !this.editableMode) {
                this.viewer = new FlipbookViewer(viewerEl);
                this.viewer.start();
            }
        }
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        this.viewer?.destroy();
        this._changeContent(() => {
            // The editor only saves which flipbook to show, not its content.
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
        this.options.wysiwyg?.odooEditor.observerUnactive("myndaris_flipbook");
        change();
        this.options.wysiwyg?.odooEditor.observerActive("myndaris_flipbook");
    },
});
