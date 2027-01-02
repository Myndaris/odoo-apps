import options from "@web_editor/js/editor/snippets.options";
import wUtils from "@website/js/utils";

options.registry.MyndarisFlipbook = options.Class.extend({
    /**
     * @override
     */
    init() {
        this._super(...arguments);
        this.orm = this.bindService("orm");
    },
    /**
     * Show the newest flipbook, so that the block is useful from the beginning.
     *
     * @override
     */
    async onBuilt() {
        await this._super(...arguments);
        const { dataset } = this.$target[0];
        if (dataset.flipbookId) {
            return;
        }
        const [flipbook] = await this.orm.searchRead(
            "myndaris.flipbook",
            [...wUtils.websiteDomain(this), ["is_published", "=", true]],
            ["id"],
            { limit: 1, order: "id desc" }
        );
        if (flipbook) {
            dataset.flipbookId = flipbook.id;
            await this._refreshPublicWidgets();
        }
    },
});
