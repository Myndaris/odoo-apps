/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import options from "@web_editor/js/editor/snippets.options";
import wUtils from "@website/js/utils";

options.registry.MyndarisProductQuiz = options.Class.extend({
    init() {
        this._super(...arguments);
        this.orm = this.bindService("orm");
    },
    /**
     * Show the last quiz, or ask for the title of the first one.
     *
     * @override
     */
    async onBuilt() {
        await this._super(...arguments);
        if (this.$target[0].dataset.quizId) {
            return;
        }
        const [quiz] = await this.orm.searchRead("myndaris.quiz", wUtils.websiteDomain(this), ["id"], {
            limit: 1,
        });
        if (quiz) {
            this.$target[0].dataset.quizId = quiz.id;
        } else {
            await this.createQuiz();
        }
    },

    //--------------------------------------------------------------------------
    // Options
    //--------------------------------------------------------------------------

    /**
     * Ask for a title and create a quiz with sample questions, which are changed later.
     *
     * @see this.selectClass for parameters
     */
    async createQuiz(previewMode, widgetValue, params) {
        let name;
        try {
            const { val } = await wUtils.prompt({
                id: "editor_new_myndaris_quiz",
                window_title: _t("New product quiz"),
                input: _t("Title"),
                default: _t("Which product suits you?"),
            });
            name = val.trim();
        } catch {
            return; // Closed without an answer.
        }
        if (name) {
            this.$target[0].dataset.quizId = await this.orm.call("myndaris.quiz", "create_from_editor", [name]);
        }
    },
    /**
     * @see this.selectClass for parameters
     */
    editQuiz(previewMode, widgetValue, params) {
        const quizId = parseInt(this.$target[0].dataset.quizId);
        window.open(`/odoo/action-myndaris_product_quiz.quiz_action/${quizId || "new"}`, "_blank");
    },
});
