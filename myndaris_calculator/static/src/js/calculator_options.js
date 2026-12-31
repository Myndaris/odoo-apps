import options from "@web_editor/js/editor/snippets.options";

options.registry.MyndarisCalculator = options.Class.extend({
    /**
     * Open the form of the calculator of the block in a new tab.
     *
     * @see this.selectClass for parameters
     */
    openCalculator() {
        const id = parseInt(this.$target[0].dataset.calculatorId) || "new";
        window.open(`/odoo/action-myndaris_calculator.calculator_action/${id}`, "_blank", "noopener");
    },
});
