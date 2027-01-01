import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { MtmDialog } from "./mtm_dialog";

/**
 * Button on the form of the product to check its prices.
 */
export class MtmTryPrice extends Component {
    static template = "myndaris_made_to_measure.MtmTryPrice";
    props = useProps({ ...standardWidgetProps });

    setup() {
        this.dialog = useService("dialog");
        this.orm = useService("orm");
    }

    async onClick() {
        const { record } = this.props;
        if (!(await record.save())) {
            return;
        }
        const [productId] = await this.orm.search("product.product", [["product_tmpl_id", "=", record.resId]], { limit: 1 });
        if (productId) {
            this.dialog.add(MtmDialog, { productId });
        }
    }
}

registry.category("view_widgets").add("mtm_try_price", { component: MtmTryPrice });
