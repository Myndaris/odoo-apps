import { Component, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

const PREVIEW_FIELDS = [
    "source",
    "max_products",
    "layout",
    "color_button",
    "color_background",
    "button_text",
    "show_price",
    "show_old_price",
    "show_availability",
    "show_shop_name",
    "show_credit",
];

/** The cards as the other websites show them, with the values being chosen in the form. */
export class ProductEmbedPreview extends Component {
    static template = "myndaris_product_embed.Preview";
    static props = { ...standardWidgetProps };

    setup() {
        this.state = useState({ height: 200 });
    }

    get url() {
        const { data } = this.props.record;
        const values = {
            website_id: data.website_id[0],
            category_id: data.category_id[0] || false,
            lang_id: data.lang_id[0] || false,
            product_ids: data.product_ids.currentIds,
        };
        for (const name of PREVIEW_FIELDS) {
            values[name] = data[name];
        }
        return `/product-embed/preview?values=${encodeURIComponent(JSON.stringify(values))}`;
    }

    onLoad(ev) {
        const content = ev.target.contentDocument?.querySelector(".o_mpe");
        if (content) {
            this.state.height = Math.ceil(content.getBoundingClientRect().height);
        }
    }
}

registry.category("view_widgets").add("myndaris_product_embed_preview", {
    component: ProductEmbedPreview,
});
