import { BaseOptionComponent } from "@html_builder/core/utils";
import { SNIPPET_SPECIFIC } from "@html_builder/utils/option_sequence";
import { Plugin } from "@html_editor/plugin";
import { withSequence } from "@html_editor/utils/resource";
import { registry } from "@web/core/registry";

export class DownloadsOption extends BaseOptionComponent {
    static template = "myndaris_downloads.DownloadsOption";
    static selector = ".s_myndaris_downloads";
}

export class DownloadsOptionPlugin extends Plugin {
    static id = "myndarisDownloadsOption";
    resources = {
        builder_options: [withSequence(SNIPPET_SPECIFIC, DownloadsOption)],
        // Allow dropping the block in a column or in the footer, next to a text.
        so_content_addition_selector: [".s_myndaris_downloads"],
    };
}

registry.category("website-plugins").add(DownloadsOptionPlugin.id, DownloadsOptionPlugin);
