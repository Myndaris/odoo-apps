import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";

const MESSAGE_MODEL = "myndaris.form.inbox.message";
const UPDATE_NOTICE = "myndaris_form_inbox/update";

/** Number of new form messages in the top bar, for the users of the inbox. */
export class FormInboxBadge extends Component {
    static template = "myndaris_form_inbox.Badge";
    static props = {};

    setup() {
        this.action = useService("action");
        this.orm = useService("orm");
        this.busService = useService("bus_service");
        this.state = useState({ hasAccess: false, count: 0 });
        this.updateCount = this.updateCount.bind(this);
        onWillStart(() => {
            // Without waiting for it, so as not to delay the top bar.
            this.start();
        });
        onWillUnmount(() => this.busService.unsubscribe(UPDATE_NOTICE, this.updateCount));
    }

    async start() {
        this.state.hasAccess = await user.hasGroup("myndaris_form_inbox.group_user");
        if (this.state.hasAccess) {
            this.busService.subscribe(UPDATE_NOTICE, this.updateCount);
            await this.updateCount();
        }
    }

    async updateCount() {
        this.state.count = await this.orm.silent.searchCount(MESSAGE_MODEL, [["state", "=", "new"]]);
    }

    openInbox() {
        this.action.doAction("myndaris_form_inbox.action_messages", {
            additionalContext: { search_default_new: this.state.count ? 1 : 0 },
            clearBreadcrumbs: true,
        });
    }
}

registry
    .category("systray")
    .add("myndaris_form_inbox.Badge", { Component: FormInboxBadge }, { sequence: 30 });
