import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { RecipeFilters, RecipePage } from "@myndaris_recipes/js/recipe_page";

export class RecipePageInteraction extends Interaction {
    static selector = ".o_myndaris_recipe";

    start() {
        const page = new RecipePage(this.el);
        this.registerCleanup(() => page.destroy());
    }
}

export class RecipeFiltersInteraction extends Interaction {
    static selector = ".o_myndaris_recipes_filters";

    start() {
        const filters = new RecipeFilters(this.el);
        this.registerCleanup(() => filters.destroy());
    }
}

registry.category("public.interactions").add("myndaris_recipes.recipe_page", RecipePageInteraction);
registry.category("public.interactions").add("myndaris_recipes.recipe_filters", RecipeFiltersInteraction);
