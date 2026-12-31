import { FileInput } from "@web/core/file_input/file_input";
import { registry } from "@web/core/registry";
import {
    many2ManyBinaryField,
    Many2ManyBinaryField,
} from "@web/views/fields/many2many_binary/many2many_binary_field";

/**
 * Photos of a job order: a grid of thumbnails instead of a list of files. They are uploaded with the
 * id 0 and linked when the job order is saved, so that the ones never saved can be deleted later.
 */
export class WorkshopPhotosField extends Many2ManyBinaryField {
    static template = "myndaris_workshop.WorkshopPhotosField";
    static components = { FileInput };

    get files() {
        return super.files.sort((a, b) => a.id - b.id);
    }
}

registry.category("fields").add("myndaris_workshop_photos", {
    ...many2ManyBinaryField,
    component: WorkshopPhotosField,
});
