import { registry } from "@web/core/registry";
import { ReferenceField, referenceField } from "@web/views/fields/reference/reference_field";

/** Reference field that always points to a product, so there is no need to choose the model first. */
export class DownloadsProductField extends ReferenceField {
    getRelation() {
        return super.getRelation() || "product.template";
    }
}

registry.category("fields").add("myndaris_downloads_product", {
    ...referenceField,
    component: DownloadsProductField,
    extractProps() {
        return { ...referenceField.extractProps(...arguments), hideModel: true };
    },
});
