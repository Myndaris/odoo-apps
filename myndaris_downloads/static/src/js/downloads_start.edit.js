import { registry } from "@web/core/registry";
import { DownloadsBlock } from "./downloads_start";

/** The website editor shows the block as the visitors see it. */
registry.category("public.interactions.edit").add("myndaris_downloads.block", {
    Interaction: DownloadsBlock,
});
