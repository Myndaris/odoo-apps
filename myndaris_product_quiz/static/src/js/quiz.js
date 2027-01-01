import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { QuizWidget } from "./quiz_widget";

export class ProductQuiz extends Interaction {
    static selector = ".o_myndaris_quiz";

    setup() {
        this.widget = new QuizWidget(this.el, {
            addToCart: (product) => this.services.cart.add(product),
            isEditing: this.isEditing,
        });
    }

    get isEditing() {
        return false;
    }

    async willStart() {
        await this.waitFor(this.widget.load());
    }

    start() {
        this.widget.start();
    }

    destroy() {
        this.widget.destroy();
    }
}

registry.category("public.interactions").add("myndaris_product_quiz.quiz", ProductQuiz);
