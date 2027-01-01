import { registry } from "@web/core/registry";
import { GraphModel } from "@web/views/graph/graph_model";
import { graphView } from "@web/views/graph/graph_view";

/** Odoo draws the days without data as 0, which would look like a real temperature: leave them out. */
export class FoodSafetyGraphModel extends GraphModel {
    load(searchParams) {
        const context = { ...searchParams.context, fill_temporal: false };
        return super.load({ ...searchParams, context });
    }

    _getData() {
        const data = super._getData(...arguments);
        if (this.metaData.mode === "line") {
            for (const dataset of data.datasets) {
                dataset.data = dataset.data.map((value, index) =>
                    dataset.domains[index].length ? value : null
                );
                dataset.spanGaps = true;
            }
        }
        return data;
    }
}

registry.category("views").add("myndaris_food_graph", { ...graphView, Model: FoodSafetyGraphModel });
