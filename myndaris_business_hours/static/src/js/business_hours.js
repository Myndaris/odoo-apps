/** @odoo-module **/

import publicWidget from "@web/legacy/js/public/public_widget";
import { rpc } from "@web/core/network/rpc";

const RETRY_SECONDS = 60;
// Pages opened by many visitors must not ask for the new content at the same second.
const MAX_JITTER_SECONDS = 5;

/**
 * Loads the opening hours when the page is visited, so that they are right even if the page comes
 * from a cache, and again when they change (opening, closing or midnight).
 */
publicWidget.registry.MyndarisBusinessHours = publicWidget.Widget.extend({
    selector: ".s_myndaris_business_hours",
    disabledInEditableMode: false,

    /**
     * @override
     */
    init() {
        this._super(...arguments);
        this.hours = null;
        this.refreshAt = Infinity;
        this._onWakeUp = this._onWakeUp.bind(this);
    },
    /**
     * @override
     */
    async willStart() {
        await Promise.all([this._super(...arguments), this._fetchHours()]);
    },
    /**
     * @override
     */
    start() {
        this._render();
        if (!this.editableMode) {
            // Timers stop while the device sleeps or the page is kept in the history of the browser.
            document.addEventListener("visibilitychange", this._onWakeUp);
            window.addEventListener("pageshow", this._onWakeUp);
            this._planRefresh();
        }
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        clearTimeout(this.timer);
        document.removeEventListener("visibilitychange", this._onWakeUp);
        window.removeEventListener("pageshow", this._onWakeUp);
        // The hours of today must not be saved in the page by the editor.
        this._setContent("");
        this._super(...arguments);
    },

    //--------------------------------------------------------------------------
    // Private
    //--------------------------------------------------------------------------

    /**
     * @private
     */
    async _fetchHours() {
        try {
            this.hours = await rpc("/myndaris_business_hours/hours", {}, { silent: true });
        } catch {
            this.hours = null;
        }
    },
    /**
     * Without an answer, an old "open now" could be false: show nothing until the next try.
     *
     * @private
     */
    _render() {
        this._setContent(this.hours ? this.hours.html : "");
    },
    /**
     * @private
     * @param {string} html rendered and escaped by the server
     */
    _setContent(html) {
        const contentEl = this.el.querySelector(".o_myndaris_hours_content");
        if (contentEl) {
            this.options.wysiwyg?.odooEditor.observerUnactive("myndaris_business_hours");
            contentEl.innerHTML = html;
            this.options.wysiwyg?.odooEditor.observerActive("myndaris_business_hours");
        }
    },
    /**
     * @private
     */
    _planRefresh() {
        clearTimeout(this.timer);
        this.refreshAt = Infinity;
        const seconds = this.hours ? this.hours.refresh : RETRY_SECONDS;
        if (seconds) {
            const delay = (seconds + Math.random() * MAX_JITTER_SECONDS) * 1000;
            this.refreshAt = Date.now() + delay;
            this.timer = setTimeout(this._onWakeUp, delay);
        }
    },

    //--------------------------------------------------------------------------
    // Handlers
    //--------------------------------------------------------------------------

    /**
     * @private
     */
    async _onWakeUp() {
        // A margin of one second: timers can be a bit early.
        if (document.visibilityState !== "visible" || Date.now() < this.refreshAt - 1000) {
            return;
        }
        this.refreshAt = Infinity;
        await this._fetchHours();
        if (!this.isDestroyed()) {
            this._render();
            this._planRefresh();
        }
    },
});

export default publicWidget.registry.MyndarisBusinessHours;
