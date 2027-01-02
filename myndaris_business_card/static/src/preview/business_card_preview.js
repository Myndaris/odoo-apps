import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

/** Phone next to the form with the card as visitors will see it. */
export class BusinessCardPreview extends Component {
    static template = "myndaris_business_card.BusinessCardPreview";
    props = useProps(standardWidgetProps);

    get url() {
        const { resId, data } = this.props.record;
        if (!resId) {
            return "";
        }
        // The design and colors are shown while they are chosen; the rest, when the card is saved.
        const params = new URLSearchParams({
            own_design: data.own_design ? "1" : "0",
            design: data.design || "",
            color: data.color || "",
            color_accent: data.color_accent || "",
            state: data.state,
            saved: String(data.write_date),
        });
        return `/card/preview/${resId}?${params}`;
    }
}

registry.category("view_widgets").add("myndaris_business_card_preview", {
    component: BusinessCardPreview,
});
