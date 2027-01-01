import { Plugin } from "@html_editor/plugin";
import { registry } from "@web/core/registry";

export class DownloadsOptionPlugin extends Plugin {
    static id = "myndarisDownloadsOption";
    resources = {
        // Allow dropping the block in a column or in the footer, next to a text.
        so_content_addition_selectors: [".s_myndaris_downloads"],
    };
}

registry.category("website-plugins").add(DownloadsOptionPlugin.id, DownloadsOptionPlugin);
