import { registry } from "@web/core/registry";
import { CalculatorBlock } from "./calculator";

/**
 * In the website editor the block shows its calculator, but it cannot be used there.
 */
registry.category("public.interactions.edit").add("myndaris_calculator.calculator_block", {
    Interaction: CalculatorBlock,
});
