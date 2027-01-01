import publicWidget from "@web/legacy/js/public/public_widget";
import { RecipeFilters, RecipePage } from "@myndaris_recipes/js/recipe_page";

publicWidget.registry.MyndarisRecipePage = publicWidget.Widget.extend({
    selector: ".o_myndaris_recipe",

    start() {
        this.page = new RecipePage(this.el);
        return this._super(...arguments);
    },

    destroy() {
        this.page?.destroy();
        this._super(...arguments);
    },
});

publicWidget.registry.MyndarisRecipeFilters = publicWidget.Widget.extend({
    selector: ".o_myndaris_recipes_filters",

    start() {
        this.filters = new RecipeFilters(this.el);
        return this._super(...arguments);
    },

    destroy() {
        this.filters?.destroy();
        this._super(...arguments);
    },
});
