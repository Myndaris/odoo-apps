import { BuilderAction } from "@html_builder/core/builder_action";
import { Plugin } from "@html_editor/plugin";
import { registry } from "@web/core/registry";

/**
 * Choose the calculator of the block. Only its id is kept in the page.
 */
export class CalculatorSelectAction extends BuilderAction {
    static id = "myndarisCalculatorSelect";

    apply({ editingElement, value }) {
        editingElement.dataset.calculatorId = JSON.parse(value).id;
    }

    clean({ editingElement }) {
        delete editingElement.dataset.calculatorId;
    }

    getValue({ editingElement }) {
        const id = parseInt(editingElement.dataset.calculatorId);
        return id ? JSON.stringify({ id }) : undefined;
    }
}

export class CalculatorOpenAction extends BuilderAction {
    static id = "myndarisCalculatorOpen";

    setup() {
        this.preview = false;
    }

    apply({ editingElement }) {
        const id = parseInt(editingElement.dataset.calculatorId) || "new";
        window.open(`/odoo/action-myndaris_calculator.calculator_action/${id}`, "_blank", "noopener");
    }
}

export class CalculatorOptionPlugin extends Plugin {
    static id = "myndarisCalculatorOption";
    resources = {
        builder_actions: { CalculatorSelectAction, CalculatorOpenAction },
        // Allow dropping the block in a column, next to a text.
        so_content_addition_selectors: [".s_myndaris_calculator"],
    };
}

registry.category("website-plugins").add(CalculatorOptionPlugin.id, CalculatorOptionPlugin);
