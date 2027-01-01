import { Component } from "@odoo/owl";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { session } from "@web/session";

const { DateTime } = luxon;

/** Warning in the top bar while the emails to customers are paused. */
export class EmailPauseSystray extends Component {
    static template = "myndaris_email_control.PauseSystray";
    static props = {};

    setup() {
        this.action = useService("action");
    }

    get pauses() {
        return (session.myndaris_email_pauses || []).filter(
            (pause) => deserializeDateTime(pause.until) > DateTime.now()
        );
    }

    get details() {
        return this.pauses
            .map((pause) => {
                const until = formatDateTime(deserializeDateTime(pause.until), { showSeconds: false });
                return `${pause.company}: ${until}`;
            })
            .join("\n");
    }

    openPanel() {
        if (user.isSystem) {
            this.action.doAction("myndaris_email_control.action_open_panel");
        }
    }
}

registry.category("systray").add(
    "myndaris_email_control.PauseSystray",
    { Component: EmailPauseSystray },
    { sequence: 110 }
);
