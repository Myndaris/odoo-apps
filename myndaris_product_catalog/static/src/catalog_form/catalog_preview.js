import { Component, onWillUnmount, useEffect, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { url } from "@web/core/utils/urls";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

const SECONDS = 3;

/** The PDF next to the form or, while it is being generated, its progress. */
export class CatalogPreview extends Component {
    static template = "myndaris_product_catalog.CatalogPreview";
    static props = { ...standardWidgetProps };

    setup() {
        this.orm = useService("orm");
        this.progress = useState({ value: 0 });
        this.timer = null;
        useEffect(
            (running) => {
                this.progress.value = this.props.record.data.progress;
                if (running) {
                    this.wait();
                }
                return () => clearTimeout(this.timer);
            },
            () => [this.isRunning, this.props.record.resId]
        );
        onWillUnmount(() => {
            this.closed = true;
            clearTimeout(this.timer);
        });
    }

    get isRunning() {
        return this.props.record.data.state === "running";
    }

    get barStyle() {
        return `width: ${Math.max(this.progress.value, 3)}%`;
    }

    get viewerUrl() {
        const { resId, resModel, data } = this.props.record;
        if (!resId || !data.pdf_size) {
            return "";
        }
        // The date changes with each PDF, so the browser never shows an old one
        const file = url("/web/content", { model: resModel, id: resId, field: "pdf_file", unique: data.generated_on.toMillis() });
        return `/web/static/lib/pdfjs/web/viewer.html?file=${encodeURIComponent(file)}#zoom=page-width&pagemode=none`;
    }

    wait() {
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.update(), SECONDS * 1000);
    }

    async update() {
        const { resId, resModel } = this.props.record;
        const [catalog] = await this.orm.silent.read(resModel, [resId], ["state", "progress"]);
        if (this.closed || resId !== this.props.record.resId) {
            return;
        }
        if (catalog?.state === "running") {
            this.progress.value = catalog.progress;
            this.wait();
        } else {
            await this.props.record.load();
        }
    }
}

registry.category("view_widgets").add("myndaris_catalog_preview", {
    component: CatalogPreview,
});
