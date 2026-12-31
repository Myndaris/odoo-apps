/** @odoo-module **/

import publicWidget from "@web/legacy/js/public/public_widget";
import { PollWidget } from "./poll_widget";

/**
 * In the website editor the poll is only shown: nobody can vote there.
 */
publicWidget.registry.MyndarisPoll = publicWidget.Widget.extend({
    selector: ".o_myndaris_poll",
    disabledInEditableMode: false,

    /**
     * @override
     */
    async willStart() {
        this.poll = new PollWidget(this.el, { isEditing: this.editableMode });
        await Promise.all([this._super(...arguments), this.poll.load()]);
    },
    /**
     * @override
     */
    start() {
        this._changeContent(() => this.poll.start());
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        this._changeContent(() => this.poll?.destroy());
        this._super(...arguments);
    },

    //--------------------------------------------------------------------------
    // Private
    //--------------------------------------------------------------------------

    /**
     * Change the poll without adding a step to the history of the editor.
     *
     * @private
     * @param {Function} change
     */
    _changeContent(change) {
        this.options.wysiwyg?.odooEditor.observerUnactive("myndaris_poll");
        change();
        this.options.wysiwyg?.odooEditor.observerActive("myndaris_poll");
    },
});

export default publicWidget.registry.MyndarisPoll;
