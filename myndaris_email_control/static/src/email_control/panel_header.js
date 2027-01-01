import { Component, onWillStart, useState } from "@odoo/owl";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { useBus, useService } from "@web/core/utils/hooks";
import { useDebounced } from "@web/core/utils/timing";
import { RELOAD_FIGURES } from "./email_switch";

/** Status, pause button and figures shown above the list of automatic emails. */
export class EmailControlHeader extends Component {
    static template = "myndaris_email_control.PanelHeader";
    static props = { list: Object };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ data: null });
        const reload = useDebounced(() => this.load(), 300);
        useBus(this.props.list.model.bus, "update", reload);
        useBus(this.env.bus, RELOAD_FIGURES, reload);
        onWillStart(() => this.load());
    }

    async load() {
        this.state.data = await this.orm.call("myndaris.email.rule", "get_panel_data");
    }

    get pausedUntil() {
        const { paused_until } = this.state.data;
        return paused_until ? formatDateTime(deserializeDateTime(paused_until), { showSeconds: false }) : "";
    }

    openPause() {
        this.action.doAction("myndaris_email_control.action_email_pause");
    }

    async resume() {
        const action = await this.orm.call("res.company", "action_myndaris_email_resume");
        this.action.doAction(action);
    }

    openStopped() {
        this.action.doAction("myndaris_email_control.action_email_stopped");
    }
}
