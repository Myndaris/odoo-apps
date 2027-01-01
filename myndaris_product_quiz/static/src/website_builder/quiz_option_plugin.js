import { BaseOptionComponent } from "@html_builder/core/base_option_component";
import { BuilderAction } from "@html_builder/core/builder_action";
import { InputConfirmationDialog } from "@html_builder/snippets/input_confirmation_dialog";
import { Plugin } from "@html_editor/plugin";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";

/** The quizzes that can be shown on the website being edited. */
function getQuizDomain(services) {
    return [["website_id", "in", [false, services.website.currentWebsite.id]]];
}

export class QuizOption extends BaseOptionComponent {
    static id = "myndaris_product_quiz_option";
    static template = "myndaris_product_quiz.QuizOption";

    setup() {
        super.setup();
        this.domain = getQuizDomain(this.services);
    }
}

registry.category("website-options").add(QuizOption.id, QuizOption);

export class QuizSelectAction extends BuilderAction {
    static id = "myndarisQuizSelect";
    apply({ editingElement, value }) {
        editingElement.dataset.quizId = JSON.parse(value).id;
    }
    getValue({ editingElement }) {
        const id = parseInt(editingElement.dataset.quizId);
        return id ? JSON.stringify({ id }) : undefined;
    }
}

export class QuizCreateAction extends BuilderAction {
    static id = "myndarisQuizCreate";
    static dependencies = ["myndarisQuizOption"];
    load({ value }) {
        return this.dependencies.myndarisQuizOption.createQuiz(value);
    }
    apply({ editingElement, loadResult: quizId }) {
        if (quizId) {
            editingElement.dataset.quizId = quizId;
        }
    }
}

export class QuizEditAction extends BuilderAction {
    static id = "myndarisQuizEdit";
    apply({ editingElement }) {
        const quizId = parseInt(editingElement.dataset.quizId);
        window.open(`/odoo/action-myndaris_product_quiz.quiz_action/${quizId || "new"}`, "_blank");
    }
}

export class QuizOptionPlugin extends Plugin {
    static id = "myndarisQuizOption";
    static shared = ["createQuiz"];
    resources = {
        builder_actions: { QuizSelectAction, QuizCreateAction, QuizEditAction },
        on_snippet_dropped_handlers: this.onSnippetDropped.bind(this),
    };

    /** Show the last quiz, or ask for the title of the first one. */
    async onSnippetDropped({ snippetEl }) {
        if (!snippetEl.matches(".s_myndaris_quiz") || snippetEl.dataset.quizId) {
            return;
        }
        const domain = getQuizDomain(this.services);
        const [quiz] = await this.services.orm.searchRead("myndaris.quiz", domain, ["id"], {
            limit: 1,
        });
        if (this.isDestroyed) {
            return;
        }
        const quizId = quiz?.id || (await this.createQuiz());
        if (!quizId) {
            return true; // Cancel the block.
        }
        snippetEl.dataset.quizId = quizId;
    }

    /**
     * Ask for a title and create a quiz with sample questions, which are changed later.
     *
     * @param {string} [title]
     * @returns {Promise<number|undefined>}
     */
    async createQuiz(title) {
        let name;
        await new Promise((resolve) => {
            this.services.dialog.add(
                InputConfirmationDialog,
                {
                    title: _t("New product quiz"),
                    inputLabel: _t("Title"),
                    defaultValue: title || _t("Which product suits you?"),
                    confirmLabel: _t("Create"),
                    confirm: (value) => {
                        name = value?.trim();
                    },
                    cancel: () => {},
                },
                { onClose: resolve }
            );
        });
        if (name) {
            return this.services.orm.call("myndaris.quiz", "create_from_editor", [name], {
                context: { website_id: this.services.website.currentWebsite.id },
            });
        }
    }
}

registry.category("website-plugins").add(QuizOptionPlugin.id, QuizOptionPlugin);
