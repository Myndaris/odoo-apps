import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { CalculatorCard } from "./calculator_card";

/**
 * A calculator, on its own page or in a block.
 */
export class Calculator extends Interaction {
    static selector = ".o_myndaris_calculator";

    start() {
        this.card = new CalculatorCard(this.el);
        this.card.start();
    }

    destroy() {
        this.card?.destroy();
    }
}

/**
 * The block of the website editor. It loads its calculator on every visit, so that the changes made
 * in the backend are always seen.
 */
export class CalculatorBlock extends Interaction {
    static selector = ".s_myndaris_calculator";

    setup() {
        this.slotEl = this.el.querySelector(".o_myndaris_calculator_slot");
        this.html = "";
    }

    async willStart() {
        try {
            this.html = await this.waitFor(
                rpc(
                    "/myndaris_calculator/block",
                    { calculator_id: parseInt(this.el.dataset.calculatorId) || false },
                    { silent: true }
                )
            );
        } catch {
            // Without the calculator, the rest of the page still works.
        }
    }

    start() {
        this.slotEl?.replaceChildren();
        if (this.html && this.slotEl) {
            const templateEl = document.createElement("template");
            // Rendered and escaped by the server.
            templateEl.innerHTML = this.html.trim();
            this.insert(templateEl.content.firstElementChild, this.slotEl);
        }
    }

    destroy() {
        // The editor must save only which calculator it is, not its content.
        this.slotEl?.replaceChildren();
    }
}

registry.category("public.interactions").add("myndaris_calculator.calculator", Calculator);
registry.category("public.interactions").add("myndaris_calculator.calculator_block", CalculatorBlock);
