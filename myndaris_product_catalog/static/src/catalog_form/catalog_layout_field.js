import { Component, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

let nextId = 0;

/** Layouts of the catalog with a small drawing of each one. */
export class CatalogLayoutField extends Component {
    static template = "myndaris_product_catalog.CatalogLayoutField";
    props = useProps(standardFieldProps);

    setup() {
        this.id = `myndaris_catalog_layout_${nextId++}`;
    }

    get value() {
        return this.props.record.data[this.props.name];
    }

    get items() {
        return this.props.record.fields[this.props.name].selection.map(([value, label]) => ({
            value,
            label,
            shapes: this.getShapes(value),
        }));
    }

    /** Rectangles of the drawing, on a page of 60 x 84: photos in the main color and texts in gray. */
    getShapes(layout) {
        const shapes = [];
        const photo = (x, y, width, height) => shapes.push({ x, y, width, height, photo: true });
        const text = (x, y, width, height = 2) => shapes.push({ x, y, width, height, photo: false });
        const columns = { grid_2: 2, grid_3: 3, grid_4: 4 }[layout];
        if (columns) {
            const width = (52 - 4 * (columns - 1)) / columns;
            const height = (76 - 4 * (columns - 1)) / columns;
            for (let index = 0; index < columns * columns; index++) {
                const x = 4 + (index % columns) * (width + 4);
                const y = 4 + Math.floor(index / columns) * (height + 4);
                photo(x, y, width, height - 7);
                text(x, y + height - 5, width * 0.8);
                text(x, y + height - 1.5, width * 0.45, 1.5);
            }
        } else if (layout === "list") {
            for (let y = 4; y < 76; y += 13) {
                photo(4, y, 11, 11);
                text(18, y + 1.5, 22);
                text(18, y + 5.5, 17, 1.5);
                text(46, y + 4, 10);
            }
        } else if (layout === "sheet") {
            text(4, 4, 30, 3);
            photo(4, 10, 52, 38);
            text(4, 52, 30);
            text(4, 56, 27, 1.5);
            text(4, 59.5, 29, 1.5);
            text(40, 52, 16, 9);
            text(4, 68, 52, 1.5);
            text(4, 72, 52, 1.5);
            text(4, 76, 52, 1.5);
        } else {
            photo(4, 4, 52, 4);
            for (let y = 11.5; y < 79; y += 5) {
                text(4, y, 28);
                text(46, y, 10);
            }
        }
        return shapes;
    }

    onChange(value) {
        this.props.record.update({ [this.props.name]: value });
    }
}

registry.category("fields").add("myndaris_catalog_layout", {
    component: CatalogLayoutField,
    displayName: _t("Catalog layouts"),
    supportedTypes: ["selection"],
});
