import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

const RETRY_SECONDS = 60;
// Pages opened by many visitors must not ask for the new content at the same second.
const MAX_JITTER_SECONDS = 5;

/**
 * Loads the opening hours when the page is visited, so that they are right even if the page comes
 * from a cache, and again when they change (opening, closing or midnight).
 */
export class BusinessHours extends Interaction {
    static selector = ".s_myndaris_business_hours";
    // Timers stop while the device sleeps or the page is kept in the history of the browser.
    dynamicContent = {
        _document: { "t-on-visibilitychange": this.onWakeUp },
        _window: { "t-on-pageshow": this.onWakeUp },
    };

    setup() {
        this.hours = null;
        this.timer = null;
        this.refreshAt = Infinity;
    }

    async willStart() {
        await this.waitFor(this.fetchHours());
    }

    start() {
        this.render();
        this.planRefresh();
    }

    destroy() {
        clearTimeout(this.timer);
        // The hours of today must not be saved in the page by the editor.
        this.setContent("");
    }

    async fetchHours() {
        try {
            this.hours = await rpc("/myndaris_business_hours/hours", {}, { silent: true });
        } catch {
            this.hours = null;
        }
    }

    /**
     * Without an answer, an old "open now" could be false: show nothing until the next try.
     */
    render() {
        this.setContent(this.hours ? this.hours.html : "");
    }

    /**
     * @param {string} html rendered and escaped by the server
     */
    setContent(html) {
        const contentEl = this.el.querySelector(".o_myndaris_hours_content");
        if (contentEl) {
            contentEl.innerHTML = html;
        }
    }

    planRefresh() {
        clearTimeout(this.timer);
        this.refreshAt = Infinity;
        const seconds = this.hours ? this.hours.refresh : RETRY_SECONDS;
        if (seconds) {
            const delay = (seconds + Math.random() * MAX_JITTER_SECONDS) * 1000;
            this.refreshAt = Date.now() + delay;
            this.timer = this.waitForTimeout(this.onWakeUp, delay);
        }
    }

    async onWakeUp() {
        // A margin of one second: timers can be a bit early.
        if (document.visibilityState !== "visible" || Date.now() < this.refreshAt - 1000) {
            return;
        }
        this.refreshAt = Infinity;
        await this.waitFor(this.fetchHours());
        this.render();
        this.planRefresh();
    }
}

registry
    .category("public.interactions")
    .add("myndaris_business_hours.business_hours", BusinessHours);
