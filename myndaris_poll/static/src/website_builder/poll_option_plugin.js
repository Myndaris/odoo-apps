import { BaseOptionComponent } from "@html_builder/core/base_option_component";
import { BuilderAction } from "@html_builder/core/builder_action";
import { InputConfirmationDialog } from "@html_builder/snippets/input_confirmation_dialog";
import { Plugin } from "@html_editor/plugin";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";

/** The polls that can be shown on the website being edited. */
function getPollDomain(services) {
    return [["website_id", "in", [false, services.website.currentWebsite.id]]];
}

export class PollOption extends BaseOptionComponent {
    static id = "myndaris_poll_option";
    static template = "myndaris_poll.PollOption";

    setup() {
        super.setup();
        this.domain = getPollDomain(this.services);
    }
}

registry.category("website-options").add(PollOption.id, PollOption);

export class PollSelectAction extends BuilderAction {
    static id = "myndarisPollSelect";
    apply({ editingElement, value }) {
        editingElement.dataset.pollId = JSON.parse(value).id;
    }
    getValue({ editingElement }) {
        const id = parseInt(editingElement.dataset.pollId);
        return id ? JSON.stringify({ id }) : undefined;
    }
}

export class PollCreateAction extends BuilderAction {
    static id = "myndarisPollCreate";
    static dependencies = ["myndarisPollOption"];
    load({ value }) {
        return this.dependencies.myndarisPollOption.createPoll(value);
    }
    apply({ editingElement, loadResult: pollId }) {
        if (pollId) {
            editingElement.dataset.pollId = pollId;
        }
    }
}

export class PollEditAction extends BuilderAction {
    static id = "myndarisPollEdit";
    apply({ editingElement }) {
        const pollId = parseInt(editingElement.dataset.pollId);
        window.open(`/odoo/action-myndaris_poll.poll_action/${pollId || "new"}`, "_blank");
    }
}

export class PollOptionPlugin extends Plugin {
    static id = "myndarisPollOption";
    static shared = ["createPoll"];
    resources = {
        builder_actions: { PollSelectAction, PollCreateAction, PollEditAction },
        on_snippet_dropped_handlers: this.onSnippetDropped.bind(this),
        // Allow dropping the block in a column or in the footer, next to a text.
        so_content_addition_selectors: [".s_myndaris_poll"],
    };

    /** Show the last poll, or ask for the question of the first one. */
    async onSnippetDropped({ snippetEl }) {
        if (!snippetEl.matches(".s_myndaris_poll") || snippetEl.dataset.pollId) {
            return;
        }
        const domain = getPollDomain(this.services);
        const [poll] = await this.services.orm.searchRead("myndaris.poll", domain, ["id"], {
            limit: 1,
        });
        if (this.isDestroyed) {
            return;
        }
        const pollId = poll?.id || (await this.createPoll());
        if (!pollId) {
            return true; // Cancel the block.
        }
        snippetEl.dataset.pollId = pollId;
    }

    /**
     * Ask for a question and create a published poll, whose answers are changed later.
     *
     * @param {string} [question]
     * @returns {Promise<number|undefined>}
     */
    async createPoll(question) {
        let name;
        await new Promise((resolve) => {
            this.services.dialog.add(
                InputConfirmationDialog,
                {
                    title: _t("New poll"),
                    inputLabel: _t("Question"),
                    defaultValue: question,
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
            return this.services.orm.call("myndaris.poll", "create_from_editor", [
                name,
                this.services.website.currentWebsite.id,
            ]);
        }
    }
}

registry.category("website-plugins").add(PollOptionPlugin.id, PollOptionPlugin);
