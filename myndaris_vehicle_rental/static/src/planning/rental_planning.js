import { Component, onWillStart, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { serializeDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { ControlPanel } from "@web/search/control_panel/control_panel";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const { DateTime } = luxon;

const DAYS_STORAGE_KEY = "myndaris_vehicle_rental.planning_days";
const PICKUP_HOUR = 10;
const LANE_HEIGHT = 34;

// What was on the screen, to come back to it after opening a rental.
const lastView = { firstDay: false, rateId: false, search: "" };

/**
 * Planning with one line for each vehicle and one bar for each rental.
 */
export class RentalPlanning extends Component {
    static template = "myndaris_vehicle_rental.RentalPlanning";
    static components = { ControlPanel };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.keepLast = new KeepLast();
        this.lengths = [
            { days: 7, label: _t("Week") },
            { days: 14, label: _t("2 weeks") },
            { days: 30, label: _t("Month") },
        ];
        this.legend = [
            { state: "draft", label: _t("Enquiry") },
            { state: "booked", label: _t("Booked") },
            { state: "out", label: _t("On rent") },
            { state: "late", label: _t("Late") },
            { state: "returned", label: _t("Returned") },
            { state: "block", label: _t("Out of service") },
        ];
        this.state = useState({
            data: null,
            days: this.initialDays,
            rateId: lastView.rateId,
            search: lastView.search,
            onlyFree: false,
            selection: null,
        });
        onWillStart(() => this.load(lastView.firstDay));
    }

    get initialDays() {
        const stored = parseInt(browser.localStorage.getItem(DAYS_STORAGE_KEY));
        if ([7, 14, 30].includes(stored)) {
            return stored;
        }
        return browser.matchMedia("(max-width: 767.98px)").matches ? 7 : 14;
    }

    async load(firstDay) {
        const data = await this.keepLast.add(
            this.orm.call("myndaris.rental.booking", "get_planning", [firstDay, this.state.days])
        );
        this.state.data = data;
        this.state.selection = null;
        lastView.firstDay = firstDay && data.first_day;
    }

    setLength(days) {
        this.state.days = days;
        browser.localStorage.setItem(DAYS_STORAGE_KEY, days);
        return this.load(lastView.firstDay);
    }

    // --- Vehicles on the screen

    get rows() {
        const words = this.state.search.trim().toLowerCase().split(/\s+/);
        return this.state.data.rows.filter((row) => {
            const text = `${row.plate} ${row.plate.replace(/\W/g, "")} ${row.model}`.toLowerCase();
            return (
                (!this.state.rateId || row.rate_id === this.state.rateId) &&
                (!this.state.onlyFree || row.status === "free") &&
                words.every((word) => text.includes(word))
            );
        });
    }

    /** The vehicles in groups, one for each rate. */
    get groups() {
        const groups = [];
        for (const row of this.rows) {
            const last = groups[groups.length - 1];
            if (last && last.id === row.rate_id) {
                last.rows.push(row);
            } else {
                groups.push({ id: row.rate_id, name: row.rate || _t("Without rate"), rows: [row] });
            }
        }
        return groups;
    }

    setRate(ev) {
        this.state.rateId = lastView.rateId = parseInt(ev.target.value) || false;
    }

    setSearch(ev) {
        this.state.search = lastView.search = ev.target.value;
    }

    getTrackStyle(row) {
        return `height: ${row.lanes * LANE_HEIGHT + 12}px;`;
    }

    getBarStyle(bar) {
        return `left: ${bar.left}%; width: ${bar.width}%; top: ${bar.lane * LANE_HEIGHT + 7}px;`;
    }

    // --- Lists and forms

    openCounter(counter) {
        if (counter.key === "free") {
            this.state.onlyFree = !this.state.onlyFree;
            return;
        }
        if (counter.model === "myndaris.rental.communication") {
            return this.action.doAction("myndaris_vehicle_rental.rental_communication_action");
        }
        return this.action.doAction({
            type: "ir.actions.act_window",
            name: counter.label,
            res_model: counter.model,
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: counter.domain,
            context: { create: false },
        });
    }

    openForm(resModel, resId, context = {}) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            res_model: resModel,
            res_id: resId,
            views: [[false, "form"]],
            target: "current",
            context,
        });
    }

    openVehicle(row) {
        return this.action.doAction("myndaris_vehicle_rental.rental_vehicle_action", {
            viewType: "form",
            props: { resId: row.id },
        });
    }

    openVehicles() {
        return this.action.doAction("myndaris_vehicle_rental.rental_vehicle_action");
    }

    newRental(row, firstDay, lastDay) {
        const context = {};
        if (row) {
            context.default_vehicle_id = row.id;
        }
        if (firstDay) {
            const start = this.getPickup(firstDay);
            const end = DateTime.fromISO(lastDay).set({ hour: start.hour });
            context.default_date_start = serializeDateTime(start);
            context.default_date_end = serializeDateTime(end > start ? end : start.plus({ days: 1 }));
        }
        return this.openForm("myndaris.rental.booking", false, context);
    }

    getPickup(day) {
        const now = DateTime.now();
        const date = DateTime.fromISO(day);
        return date.hasSame(now, "day")
            ? now.plus({ hours: 1 }).startOf("hour")
            : date.set({ hour: PICKUP_HOUR });
    }

    // --- Dates chosen with the pointer on the free days of a vehicle

    startSelection(ev, row, index) {
        if (ev.button === 0) {
            this.state.selection = { rowId: row.id, from: index, to: index };
        }
    }

    extendSelection(ev, row, index) {
        if (this.state.selection?.rowId === row.id && ev.buttons === 1) {
            this.state.selection.to = index;
        }
    }

    cancelSelection() {
        this.state.selection = null;
    }

    isSelected(row, index) {
        const { selection } = this.state;
        return (
            selection?.rowId === row.id &&
            index >= Math.min(selection.from, selection.to) &&
            index <= Math.max(selection.from, selection.to)
        );
    }

    finishSelection(row) {
        const { selection } = this.state;
        if (selection?.rowId !== row.id) {
            return;
        }
        const [from, to] = [selection.from, selection.to].sort((a, b) => a - b);
        this.state.selection = null;
        const { days } = this.state.data;
        return this.newRental(row, days[from].date, days[to].date);
    }
}

registry.category("actions").add("myndaris_vehicle_rental.planning", RentalPlanning);
