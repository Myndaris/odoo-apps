import { registry } from "@web/core/registry";
import { ProductQuiz } from "./quiz";

/**
 * In the website editor only the first screen of the quiz is shown.
 */
const ProductQuizEdit = (I) =>
    class extends I {
        get isEditing() {
            return true;
        }
    };

registry.category("public.interactions.edit").add("myndaris_product_quiz.quiz", {
    Interaction: ProductQuiz,
    mixin: ProductQuizEdit,
});
