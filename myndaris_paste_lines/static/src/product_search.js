import { Component, t, useProps } from "@odoo/owl";
import { AutoComplete } from "@web/core/autocomplete/autocomplete";
import { _t } from "@web/core/l10n/translation";

/** Box to look for a product. Before writing anything, it proposes the products that look like the pasted text. */
export class ProductSearch extends Component {
    static template = "myndaris_paste_lines.ProductSearch";
    static components = { AutoComplete };
    props = useProps({ text: t.string(), search: t.function(), onSelect: t.function(), autofocus: t.boolean().optional() });

    get sources() {
        return [{ options: (term) => this.loadOptions(term) }];
    }

    async loadOptions(term) {
        const products = await this.props.search(term.trim() || this.props.text);
        if (!products.length) {
            return [{ label: _t("No products found") }];
        }
        return products.map((product) => ({ label: product.name, onSelect: () => this.props.onSelect(product) }));
    }
}
