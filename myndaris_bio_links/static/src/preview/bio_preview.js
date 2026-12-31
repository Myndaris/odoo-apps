import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

/** Phone next to the form with the page as visitors will see it. */
export class BioPreview extends Component {
    static template = "myndaris_bio_links.BioPreview";
    props = useProps(standardWidgetProps);

    get url() {
        const { resId, data } = this.props.record;
        if (!resId) {
            return "";
        }
        // The style and colors are shown while they are chosen; the rest, when the page is saved.
        const params = new URLSearchParams({
            style: data.style || "",
            color_background: data.color_background || "",
            color_background_end: data.color_background_end || "",
            color_button: data.color_button || "",
            color_highlight: data.color_highlight || "",
            saved: String(data.write_date),
        });
        return `/links/preview/${resId}?${params}`;
    }
}

registry.category("view_widgets").add("myndaris_bio_preview", {
    component: BioPreview,
});
