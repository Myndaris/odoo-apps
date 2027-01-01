/** @odoo-module **/

import publicWidget from "@web/legacy/js/public/public_widget";
import { cartHandlerMixin } from "@website_sale/js/website_sale_utils";
import { QuizWidget } from "./quiz_widget";

/**
 * In the website editor only the first screen of the quiz is shown.
 */
publicWidget.registry.MyndarisProductQuiz = publicWidget.Widget.extend(cartHandlerMixin, {
    selector: ".o_myndaris_quiz",
    disabledInEditableMode: false,

    /**
     * @override
     */
    async willStart() {
        this.quiz = new QuizWidget(this.el, {
            addToCart: (product) => this._addProductToCart(product),
            isEditing: this.editableMode,
        });
        await Promise.all([this._super(...arguments), this.quiz.load()]);
    },
    /**
     * @override
     */
    start() {
        this._changeContent(() => this.quiz.start());
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        this._changeContent(() => this.quiz?.destroy());
        this._super(...arguments);
    },

    //--------------------------------------------------------------------------
    // Private
    //--------------------------------------------------------------------------

    /**
     * @private
     * @param {Object} product
     * @param {number} product.productId
     */
    _addProductToCart({ productId }) {
        // The visitor stays in the result, to be able to choose more products.
        this.stayOnPageOption = true;
        return this.addToCart({ product_id: productId, add_qty: 1 });
    },
    /**
     * Change the quiz without adding a step to the history of the editor.
     *
     * @private
     * @param {Function} change
     */
    _changeContent(change) {
        this.options.wysiwyg?.odooEditor.observerUnactive("myndaris_product_quiz");
        change();
        this.options.wysiwyg?.odooEditor.observerActive("myndaris_product_quiz");
    },
});

export default publicWidget.registry.MyndarisProductQuiz;
