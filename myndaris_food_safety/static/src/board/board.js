import { Component, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const STORAGE_KEY = "myndaris_food_safety.board";
// A tablet can stay on this screen for days: refresh it, also to start the new day.
const REFRESH_EVERY = 5 * 60 * 1000;

export class FoodSafetyBoard extends Component {
    static template = "myndaris_food_safety.Board";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.saved = this.readStorage();
        this.state = useState({
            board: { sites: [], equipment: [], areas: [], staff: [], incidents: [] },
            staffId: false,
            texts: {},
            negatives: {},
            opened: {},
            wrong: false,
            ticks: {},
            problem: false,
            problemText: "",
            problemEmpty: false,
            saving: false,
        });
        onWillStart(() => {
            const params = this.props.action.params || {};
            return this.load(params.site_id || this.saved.siteId || false);
        });
        const refresh = () => {
            if (!document.hidden && !this.state.saving) {
                this.load(this.state.board.site_id, { silent: true });
            }
        };
        let timer;
        onMounted(() => {
            timer = browser.setInterval(refresh, REFRESH_EVERY);
            document.addEventListener("visibilitychange", refresh);
        });
        onWillUnmount(() => {
            browser.clearInterval(timer);
            document.removeEventListener("visibilitychange", refresh);
        });
    }

    // Data ---------------------------------------------------------------------

    readStorage() {
        try {
            return JSON.parse(browser.localStorage.getItem(STORAGE_KEY)) || {};
        } catch {
            return {};
        }
    }

    remember(values) {
        this.saved = { ...this.saved, ...values };
        browser.localStorage.setItem(STORAGE_KEY, JSON.stringify(this.saved));
    }

    async load(siteId, { silent = false } = {}) {
        const orm = silent ? this.orm.silent : this.orm;
        this.show(await orm.call("myndaris.food.site", "get_board", [siteId]));
    }

    show(board) {
        this.state.board = board;
        const known = (id) => board.staff?.some((person) => person.id === id);
        if (!known(this.state.staffId)) {
            this.state.staffId =
                board.user_staff_id || (known(this.saved.staffId) ? this.saved.staffId : false);
        }
    }

    /** Send something to the server and show the screen that comes back. */
    async send(method, args, message) {
        if (this.state.saving) {
            return false;
        }
        this.state.saving = true;
        try {
            this.show(await this.orm.call("myndaris.food.site", method, args));
        } finally {
            this.state.saving = false;
        }
        this.notification.add(message, { type: "success" });
        return true;
    }

    // Header -------------------------------------------------------------------

    get doneCount() {
        return this.state.board.total - this.state.board.pending;
    }

    get percentage() {
        const { total } = this.state.board;
        return total ? Math.round((this.doneCount / total) * 100) : 100;
    }

    get hasPlan() {
        return Boolean(this.state.board.equipment?.length || this.state.board.areas?.length);
    }

    async onSiteChange(ev) {
        const siteId = Number(ev.target.value);
        this.remember({ siteId });
        Object.assign(this.state, { texts: {}, negatives: {}, opened: {}, ticks: {}, problem: false, wrong: false });
        await this.load(siteId);
    }

    onStaffChange(ev) {
        const staffId = Number(ev.target.value) || false;
        this.state.staffId = staffId;
        this.remember({ staffId });
    }

    // Temperatures -------------------------------------------------------------

    get equipment() {
        const items = this.state.board.equipment || [];
        return [...items.filter((item) => item.left), ...items.filter((item) => !item.left)];
    }

    isOpened(item) {
        return Boolean(item.left || this.state.opened[item.id]);
    }

    open(item) {
        this.state.opened[item.id] = true;
        this.focus(item.id);
    }

    isBelowZero(item) {
        return (item.limit_type === "max" || item.limit_type === "between") && item.limit_max < 0;
    }

    isNegative(item) {
        return this.state.negatives[item.id] ?? this.isBelowZero(item);
    }

    toggleSign(item) {
        this.state.negatives[item.id] = !this.isNegative(item);
        this.changed(item);
    }

    onInput(item, ev) {
        let text = ev.target.value;
        // The minus sign has its own button, because many phone keyboards do not have it
        if (/^\s*[-\u2212]/.test(text)) {
            this.state.negatives[item.id] = true;
            text = text.replace(/^\s*[-\u2212]\s*/, "");
            ev.target.value = text;
        }
        this.state.texts[item.id] = text;
        this.changed(item);
    }

    changed(item) {
        if (this.state.problem === item.id) {
            this.closeProblem();
        }
        if (this.state.wrong === item.id) {
            this.state.wrong = false;
        }
    }

    onKeydown(item, ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.save(item);
        }
    }

    getValue(item) {
        const text = (this.state.texts[item.id] || "").trim();
        if (!/^\d{1,3}([.,]\d{0,2})?$/.test(text)) {
            return null;
        }
        const value = Math.round(parseFloat(text.replace(",", ".")) * 10) / 10;
        return value && this.isNegative(item) ? -value : value;
    }

    step(item, amount) {
        let value = this.getValue(item);
        if (value === null) {
            const limit = item.limit_type === "min" ? item.limit_min : item.limit_max;
            value = item.last_value === false ? limit : item.last_value;
        } else {
            value = Math.round((value + amount) * 10) / 10;
        }
        this.state.texts[item.id] = String(Math.abs(value));
        if (value) {
            this.state.negatives[item.id] = value < 0;
        }
        this.changed(item);
    }

    isWithinLimits(item, value) {
        if (["min", "between"].includes(item.limit_type) && value < item.limit_min) {
            return false;
        }
        return !(["max", "between"].includes(item.limit_type) && value > item.limit_max);
    }

    focus(itemId) {
        browser.setTimeout(() => document.getElementById(`o_mfs_value_${itemId}`)?.focus(), 50);
    }

    async save(item) {
        const value = this.getValue(item);
        if (value === null) {
            this.state.wrong = item.id;
            this.focus(item.id);
            return;
        }
        if (!this.isWithinLimits(item, value)) {
            this.state.problem = item.id;
            browser.setTimeout(() => document.getElementById(`o_mfs_action_${item.id}`)?.focus(), 50);
            return;
        }
        await this.sendReading(item, value, false);
    }

    async sendReading(item, value, correctiveAction) {
        const sent = await this.send(
            "board_save_reading",
            [item.id, value, this.state.staffId, correctiveAction],
            _t("%(name)s: saved", { name: item.name })
        );
        if (sent) {
            delete this.state.texts[item.id];
            delete this.state.negatives[item.id];
            delete this.state.opened[item.id];
            this.closeProblem();
            const next = this.equipment.find((other) => other.left);
            if (next) {
                this.focus(next.id);
            }
        }
    }

    // Values out of range --------------------------------------------------------

    get quickActions() {
        return [
            _t("I moved the food to other equipment."),
            _t("The door was open. I closed it and I will check it again in 30 minutes."),
            _t("I threw the food away."),
            _t("I called the technician."),
        ];
    }

    addQuickAction(text) {
        this.state.problemText = [this.state.problemText.trim(), text].filter(Boolean).join(" ");
        this.state.problemEmpty = false;
    }

    onProblemInput(ev) {
        this.state.problemText = ev.target.value;
        this.state.problemEmpty = false;
    }

    closeProblem() {
        Object.assign(this.state, { problem: false, problemText: "", problemEmpty: false });
    }

    changeValue(item) {
        this.closeProblem();
        this.focus(item.id);
    }

    async saveProblem(item) {
        const text = this.state.problemText.trim();
        if (!text) {
            this.state.problemEmpty = true;
            document.getElementById(`o_mfs_action_${item.id}`)?.focus();
            return;
        }
        await this.sendReading(item, this.getValue(item), text);
    }

    // Cleaning -------------------------------------------------------------------

    get pendingAreas() {
        return (this.state.board.areas || [])
            .map((area) => ({ ...area, tasks: area.tasks.filter((task) => task.left) }))
            .filter((area) => area.tasks.length);
    }

    get doneTasks() {
        return (this.state.board.areas || []).flatMap((area) =>
            area.tasks.filter((task) => task.done.length).map((task) => ({ ...task, area: area.name }))
        );
    }

    get otherTasks() {
        return (this.state.board.areas || []).flatMap((area) =>
            area.tasks.filter((task) => !task.left).map((task) => ({ ...task, area: area.name }))
        );
    }

    get tickedIds() {
        return Object.keys(this.state.ticks)
            .filter((id) => this.state.ticks[id])
            .map(Number);
    }

    get cleaningLabel() {
        const count = this.tickedIds.length;
        return count === 1 ? _t("Register 1 task as done") : _t("Register %s tasks as done", count);
    }

    onTick(task, ev) {
        this.state.ticks[task.id] = ev.target.checked;
    }

    async saveCleaning() {
        const sent = await this.send(
            "board_save_cleaning",
            [this.tickedIds, this.state.staffId],
            _t("Cleaning saved")
        );
        if (sent) {
            this.state.ticks = {};
        }
    }

    // Other screens --------------------------------------------------------------

    openForm(model, resId = false) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            res_model: model,
            res_id: resId,
            views: [[false, "form"]],
            target: "current",
            context: resId
                ? {}
                : { default_site_id: this.state.board.site_id, default_staff_id: this.state.staffId },
        });
    }

    openPlan() {
        return this.openForm("myndaris.food.site", this.state.board.site_id || false);
    }
}

registry.category("actions").add("myndaris_food_safety.board", FoodSafetyBoard);
