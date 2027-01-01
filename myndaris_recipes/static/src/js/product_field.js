import { registry } from "@web/core/registry";
import { ReferenceField, referenceField } from "@web/views/fields/reference/reference_field";

/** Reference field that always points to a product, so there is no need to choose the model first. */
export class RecipeProductField extends ReferenceField {
    getRelation() {
        return super.getRelation() || "product.template";
    }
}

export const recipeProductField = {
    ...referenceField,
    component: RecipeProductField,
    extractProps() {
        return { ...referenceField.extractProps(...arguments), hideModel: true };
    },
};

registry.category("fields").add("myndaris_recipe_product", recipeProductField);
