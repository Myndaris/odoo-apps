import { registry } from "@web/core/registry";
import {
    many2ManyBinaryField,
    Many2ManyBinaryField,
} from "@web/views/fields/many2many_binary/many2many_binary_field";

/**
 * Photos of a check-out or a return: a grid of thumbnails instead of a list of files.
 */
export class RentalPhotosField extends Many2ManyBinaryField {
    static template = "myndaris_vehicle_rental.RentalPhotosField";

    get files() {
        return super.files.sort((a, b) => a.id - b.id);
    }
}

registry.category("fields").add("myndaris_rental_photos", {
    ...many2ManyBinaryField,
    component: RentalPhotosField,
});
