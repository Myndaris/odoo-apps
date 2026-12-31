/** @odoo-module **/

const RETRY_SECONDS = 30;
// Browsers fire a timer at once if its delay is of more than 24 days.
const MAX_DELAY_SECONDS = 3600;
// When a poll opens or closes, the pages that are open ask again during these seconds, not all at once.
const CHANGE_SPREAD_SECONDS = 5;
const CREDIT_SELECTOR = ".o_myndaris_poll_credit";

/**
 * The mark kept by this browser after voting. Browsers can refuse to store anything, mostly in the
 * frames of other websites: then it only lasts while the page is open.
 */
const marks = {
    get(pollId) {
        try {
            return localStorage.getItem(`myndaris_poll_${pollId}`) || false;
        } catch {
            return false;
        }
    },
    set(pollId, mark) {
        try {
            localStorage.setItem(`myndaris_poll_${pollId}`, mark);
        } catch {
            // Nothing to do: the vote is already counted.
        }
    },
    delete(pollId) {
        try {
            localStorage.removeItem(`myndaris_poll_${pollId}`);
        } catch {
            // Nothing was stored.
        }
    },
};

/**
 * A poll: loads what the visitor can see of it, sends the vote and refreshes the results. It does not
 * use anything of Odoo, so that the frames for other websites do not have to load all its scripts.
 */
export class PollWidget {
    /**
     * @param {HTMLElement} el the element with the class `o_myndaris_poll`
     * @param {Object} [options]
     * @param {boolean} [options.isEditing] whether the page is open in the website editor
     */
    constructor(el, { isEditing = false } = {}) {
        this.el = el;
        this.isEditing = isEditing;
        this.pollId = parseInt(el.dataset.pollId) || 0;
        this.contentEl = el.querySelector(".o_myndaris_poll_content");
        this.key = (this.contentEl?.childElementCount && el.dataset.key) || false;
        this.mark = false;
        this.state = null;
        this.timer = null;
        this.refreshAt = Infinity;
        this.lastRequest = 0;
        this.listeners = [
            [this.el, "submit", this.onSubmit],
            [this.el, "click", this.onClick],
            [this.el, "change", this.onChange],
            [document, "visibilitychange", this.onWakeUp],
            [window, "pageshow", this.onWakeUp],
            [window, "storage", this.onWakeUp],
        ].map(([target, type, handler]) => [target, type, handler.bind(this)]);
    }

    /** Ask for the content without showing it yet. */
    async load() {
        if (!this.pollId && !this.isEditing) {
            this.state = { html: "" };
            return;
        }
        try {
            this.state = await this.call("state", { known: this.key, is_preview: this.isEditing });
        } catch {
            this.state = null;
        }
    }

    /** Show the content already loaded, and follow what the visitor does. */
    start() {
        this.render();
        if (!this.isEditing) {
            for (const [target, type, handler] of this.listeners) {
                target.addEventListener(type, handler);
            }
            this.planRefresh();
        }
    }

    destroy() {
        this.isDestroyed = true;
        clearTimeout(this.timer);
        for (const [target, type, handler] of this.listeners) {
            target.removeEventListener(type, handler);
        }
        // The votes of today must not be saved in the page by the editor.
        this.contentEl?.replaceChildren();
        this.el.classList.remove("o_myndaris_poll_empty");
    }

    async call(route, params) {
        // The one of this browser first: the visitor may have voted in another tab or block.
        const storedMark = this.isEditing ? false : marks.get(this.pollId);
        const response = await fetch(`${this.el.dataset.urlPrefix || ""}/myndaris_poll/${route}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                jsonrpc: "2.0",
                method: "call",
                params: {
                    poll_id: this.pollId,
                    mark: storedMark || this.mark,
                    is_page: Boolean(this.el.dataset.isPage),
                    ...params,
                },
            }),
        });
        const { result, error } = await response.json();
        if (error || !result) {
            throw new Error(error?.data?.message || "The poll did not answer");
        }
        if (result.mark && !this.isEditing) {
            this.mark = result.mark;
            if (result.is_mark_used) {
                marks.set(this.pollId, result.mark);
            } else if (storedMark && storedMark === marks.get(this.pollId)) {
                // Its vote no longer exists.
                marks.delete(this.pollId);
            }
        }
        return result;
    }

    //--------------------------------------------------------------------------
    // Content
    //--------------------------------------------------------------------------

    render() {
        if (!this.state || !this.contentEl) {
            return;
        }
        const { html, key } = this.state;
        if (html || html === "") {
            // Rendered and escaped by the server.
            this.contentEl.innerHTML = html;
            this.key = key || false;
            this.el.classList.toggle("o_myndaris_poll_empty", !html);
        } else {
            this.updateResults();
            for (const buttonEl of this.contentEl.querySelectorAll("button")) {
                buttonEl.disabled = false;
            }
        }
        this.limitChoices();
        this.showLocalDates();
        this.removeRepeatedCredits();
    }

    /** Change the numbers in their place, so that the bars grow from where they were. */
    updateResults() {
        for (const result of this.state.results) {
            const el = this.contentEl.querySelector(`[data-option-id="${result.id}"]`);
            if (!el) {
                continue;
            }
            el.classList.toggle("o_myndaris_poll_best", result.is_best);
            el.querySelector(".o_myndaris_poll_bar").style.setProperty(
                "--o-myndaris-poll-value",
                `${result.percentage}%`
            );
            this.setText(el, ".o_myndaris_poll_percentage", result.percentage_text);
            this.setText(el, ".o_myndaris_poll_votes", result.votes_text);
        }
        this.setText(this.contentEl, ".o_myndaris_poll_total", this.state.total_text);
    }

    setText(parentEl, selector, text) {
        const el = parentEl.querySelector(selector);
        if (el) {
            el.textContent = text;
        }
    }

    /** The server writes the dates in UTC: show them in the time of the visitor. */
    showLocalDates() {
        const options = { dateStyle: "long", timeStyle: "short" };
        // Odoo writes "sr@latin" and "sr@Cyrl", which browsers do not know.
        const lang = document.documentElement.lang.replace("@latin", "-Latn").replace("@", "-");
        let format;
        try {
            format = new Intl.DateTimeFormat(lang || undefined, options);
        } catch {
            format = new Intl.DateTimeFormat(undefined, options);
        }
        for (const timeEl of this.contentEl.querySelectorAll("time[datetime]")) {
            timeEl.textContent = format.format(new Date(timeEl.dateTime));
        }
    }

    /** With the maximum of answers already chosen, the others cannot be. */
    limitChoices() {
        const formEl = this.contentEl.querySelector(".o_myndaris_poll_form");
        const max = parseInt(formEl?.dataset.max);
        if (max) {
            const inputEls = [...formEl.querySelectorAll("input")];
            const isFull = inputEls.filter((inputEl) => inputEl.checked).length >= max;
            for (const inputEl of inputEls) {
                inputEl.disabled = isFull && !inputEl.checked;
            }
        }
    }

    /** The credit is shown once, even if the page has several polls. */
    removeRepeatedCredits() {
        const [, ...repeatedEls] = document.querySelectorAll(CREDIT_SELECTOR);
        for (const creditEl of repeatedEls) {
            creditEl.remove();
        }
    }

    showView(view) {
        const bodyEl = this.contentEl.querySelector(".o_myndaris_poll_body");
        bodyEl.dataset.view = view;
        const targetEl = bodyEl.querySelector(
            view === "form"
                ? ".o_myndaris_poll_form input:enabled"
                : ".o_myndaris_poll_results_actions button"
        );
        targetEl?.focus();
    }

    showError(text) {
        const errorEl = this.contentEl.querySelector(".o_myndaris_poll_error");
        if (errorEl) {
            errorEl.textContent = text;
            errorEl.hidden = !text;
        }
    }

    /** Explain why the vote was refused after the content has changed: in the form if there is one. */
    showRefusal(text) {
        if (this.contentEl.querySelector(".o_myndaris_poll_form")) {
            this.showView("form");
            this.showError(text);
            return;
        }
        const statusEl = this.contentEl.querySelector(".o_myndaris_poll_status");
        if (statusEl) {
            // Instead of the thanks for the vote that was already there.
            const textEl = document.createElement("p");
            textEl.textContent = text;
            statusEl.firstElementChild?.remove();
            statusEl.prepend(textEl);
            statusEl.focus({ preventScroll: true });
        }
    }

    //--------------------------------------------------------------------------
    // Live results
    //--------------------------------------------------------------------------

    /** Ask again when the poll opens or closes and, while the results are on screen, now and then. */
    planRefresh() {
        clearTimeout(this.timer);
        this.refreshAt = Infinity;
        const delays = [];
        const view = this.contentEl?.querySelector(".o_myndaris_poll_body")?.dataset.view;
        if (!this.state) {
            delays.push(RETRY_SECONDS);
        } else if (view === "results") {
            // Not all the visitors at the same second.
            delays.push(this.state.live * (1 + Math.random() / 5));
            if (this.state.change_in) {
                delays.push(this.state.change_in + Math.random() * CHANGE_SPREAD_SECONDS);
            }
        } else {
            delays.push(this.state.change_in);
        }
        const delay = Math.min(...delays.filter((seconds) => seconds > 0)) * 1000;
        if (Number.isFinite(delay)) {
            this.refreshAt = Date.now() + delay;
            this.timer = setTimeout(
                () => this.onWakeUp(),
                Math.min(delay, MAX_DELAY_SECONDS * 1000)
            );
        }
    }

    async refresh() {
        this.refreshAt = Infinity;
        const request = ++this.lastRequest;
        try {
            const state = await this.call("state", { known: this.key });
            // The visitor may have voted, or left the page, while the answer was on its way.
            if (this.isDestroyed || request !== this.lastRequest) {
                return;
            }
            this.state = state;
            this.render();
        } catch {
            // Keep what is on screen until the next try.
        }
        if (!this.isDestroyed) {
            this.planRefresh();
        }
    }

    //--------------------------------------------------------------------------
    // Handlers
    //--------------------------------------------------------------------------

    /** Hidden pages do not ask for anything: they do it when the visitor comes back. */
    onWakeUp() {
        if (document.visibilityState !== "visible" || this.isSending) {
            return;
        }
        const storedMark = marks.get(this.pollId);
        if (storedMark && storedMark !== this.mark) {
            // The visitor has voted in another tab.
            this.refresh();
            return;
        }
        if (this.refreshAt === Infinity) {
            return;
        }
        // A margin of one second: timers can be a bit early.
        if (Date.now() < this.refreshAt - 1000) {
            clearTimeout(this.timer);
            this.timer = setTimeout(
                () => this.onWakeUp(),
                Math.min(this.refreshAt - Date.now(), MAX_DELAY_SECONDS * 1000)
            );
            return;
        }
        this.refresh();
    }

    onClick(ev) {
        const view = ev.target.closest("[data-show]")?.dataset.show;
        if (view) {
            this.showView(view);
            this.planRefresh();
        }
    }

    onChange(ev) {
        if (ev.target.closest(".o_myndaris_poll_form")) {
            this.showError("");
            this.limitChoices();
        }
    }

    async onSubmit(ev) {
        const formEl = ev.target.closest(".o_myndaris_poll_form");
        if (!formEl) {
            return;
        }
        ev.preventDefault();
        if (this.isSending) {
            return;
        }
        const { defaultText, emptyText } = formEl.querySelector(".o_myndaris_poll_error").dataset;
        const optionIds = [...formEl.querySelectorAll("input:checked")].map((el) => parseInt(el.value));
        if (!optionIds.length) {
            this.showError(emptyText);
            return;
        }
        const buttonEl = formEl.querySelector("button[type=submit]");
        this.isSending = true;
        this.lastRequest++;
        buttonEl.disabled = true;
        this.showError("");
        let state;
        try {
            state = await this.call("vote", { option_ids: optionIds });
        } catch {
            buttonEl.disabled = false;
            this.showError(defaultText);
        } finally {
            this.isSending = false;
        }
        if (this.isDestroyed) {
            return;
        }
        if (state?.error && state.key === this.key) {
            // Nothing else has changed: keep the form, with the answers already chosen.
            this.state = { ...state, html: false };
            this.render();
            this.showError(state.error);
            buttonEl.focus({ preventScroll: true });
        } else if (state) {
            this.state = state;
            this.render();
            if (state.error) {
                this.showRefusal(state.error);
            } else {
                this.contentEl.querySelector(".o_myndaris_poll_status")?.focus({ preventScroll: true });
            }
        }
        this.planRefresh();
    }
}
