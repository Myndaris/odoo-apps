import { rpc } from "@web/core/network/rpc";
import publicWidget from "@web/legacy/js/public/public_widget";
import { CalculatorCard } from "./calculator_card";

/**
 * A calculator, on its own page or in a block.
 */
publicWidget.registry.MyndarisCalculator = publicWidget.Widget.extend({
    selector: ".o_myndaris_calculator",

    /**
     * @override
     */
    start() {
        this.card = new CalculatorCard(this.el);
        this.card.start();
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        this.card?.destroy();
        this._super(...arguments);
    },
});

/**
 * The block of the website editor. It loads its calculator on every visit, so that the changes made
 * in the backend are always seen.
 */
publicWidget.registry.MyndarisCalculatorBlock = publicWidget.Widget.extend({
    selector: ".s_myndaris_calculator",
    // In the website editor the block shows its calculator, but it cannot be used there.
    disabledInEditableMode: false,

    /**
     * @override
     */
    async willStart() {
        await this._super(...arguments);
        this.slotEl = this.el.querySelector(".o_myndaris_calculator_slot");
        try {
            this.html = await rpc(
                "/myndaris_calculator/block",
                { calculator_id: parseInt(this.el.dataset.calculatorId) || false },
                { silent: true }
            );
        } catch {
            // Without the calculator, the rest of the page still works.
            this.html = "";
        }
    },
    /**
     * @override
     */
    start() {
        const templateEl = document.createElement("template");
        // Rendered and escaped by the server.
        templateEl.innerHTML = this.html.trim();
        this._setContent(...templateEl.content.children);
        if (this.slotEl) {
            this.trigger_up("widgets_start_request", {
                $target: this.$(".o_myndaris_calculator_slot"),
                editableMode: this.editableMode,
            });
        }
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        // The editor must save only which calculator it is, not its content.
        this._setContent();
        this._super(...arguments);
    },

    /**
     * @private
     * @param {...HTMLElement} elements
     */
    _setContent(...elements) {
        const { odooEditor } = this.options.wysiwyg || {};
        odooEditor?.observerUnactive("myndaris_calculator");
        this.slotEl?.replaceChildren(...elements);
        odooEditor?.observerActive("myndaris_calculator");
    },
});
