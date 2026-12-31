/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import options from "@web_editor/js/editor/snippets.options";
import wUtils from "@website/js/utils";

options.registry.MyndarisPoll = options.Class.extend({
    init() {
        this._super(...arguments);
        this.orm = this.bindService("orm");
    },
    /**
     * Show the last poll, or ask for the question of the first one.
     *
     * @override
     */
    async onBuilt() {
        await this._super(...arguments);
        if (this.$target[0].dataset.pollId) {
            return;
        }
        const [poll] = await this.orm.searchRead("myndaris.poll", wUtils.websiteDomain(this), ["id"], {
            limit: 1,
        });
        if (poll) {
            this.$target[0].dataset.pollId = poll.id;
        } else {
            await this.createPoll();
        }
    },

    //--------------------------------------------------------------------------
    // Options
    //--------------------------------------------------------------------------

    /**
     * Ask for a question and create a published poll, whose answers are changed later.
     *
     * @see this.selectClass for parameters
     */
    async createPoll(previewMode, widgetValue, params) {
        let question;
        try {
            const { val } = await wUtils.prompt({
                id: "editor_new_myndaris_poll",
                window_title: _t("New poll"),
                input: _t("Question"),
            });
            question = val.trim();
        } catch {
            return; // Closed without an answer.
        }
        if (question) {
            let websiteId;
            this.trigger_up("context_get", {
                callback: (context) => {
                    websiteId = context["website_id"];
                },
            });
            this.$target[0].dataset.pollId = await this.orm.call("myndaris.poll", "create_from_editor", [
                question,
                websiteId,
            ]);
        }
    },
    /**
     * @see this.selectClass for parameters
     */
    editPoll(previewMode, widgetValue, params) {
        const pollId = parseInt(this.$target[0].dataset.pollId);
        window.open(`/odoo/action-myndaris_poll.poll_action/${pollId || "new"}`, "_blank");
    },
});
