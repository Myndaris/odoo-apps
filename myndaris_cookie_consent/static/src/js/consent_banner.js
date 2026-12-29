// Banner, panel and notices of blocked content. The choice itself and the blocking are in
// consent_head.js. This file is in the minimal bundle, so that the banner does not wait for the
// rest of the JavaScript of the website: it must not import anything outside that bundle.

const HASH = "#cookie-settings";
// Containers of Odoo with their own size: the notice fills them, as the frame does.
const FILL_SELECTOR = ".media_iframe_video, .s_map .map_container";
// There is no room for a notice in the videos used as a background.
const SILENT_SELECTOR = ".o_background_video, .o_bg_video_container";

/**
 * @param {Element} el
 * @returns {boolean}
 */
function isShown(el) {
    return el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
}

/**
 * @param {Date} date
 * @returns {string} in the language of the page
 */
function formatDate(date) {
    // Odoo writes some languages in a way that browsers do not know, such as "sr@latin".
    const lang = document.documentElement.lang.replace("@latin", "-Latn").replace("@", "-");
    try {
        return date.toLocaleString(lang || undefined);
    } catch {
        return date.toLocaleString();
    }
}

class ConsentBanner {
    /**
     * @param {HTMLElement} rootEl
     * @param {Object} api - see consent_head.js
     */
    constructor(rootEl, api) {
        this.rootEl = rootEl;
        this.api = api;
        this.bannerEl = rootEl.querySelector(".o_mcc_banner");
        this.panelEl = rootEl.querySelector(".o_mcc_panel");
        this.reopenEl = rootEl.querySelector(".o_mcc_reopen");
        this.statusEl = rootEl.querySelector(".o_mcc_status");
        this.noticeTemplateEl = rootEl.querySelector(".o_mcc_notice_template");
        this.notices = new Map();
    }

    start() {
        this.rootEl.addEventListener("click", (ev) => this.onRootClick(ev));
        document.addEventListener("click", (ev) => this.onDocumentClick(ev));
        document.addEventListener("myndaris_cookie_consent", () => this.update());
        document.addEventListener("myndaris_cookie_consent_held", (ev) => this.addNotice(ev.detail.el));
        document.addEventListener("myndaris_cookie_consent_released", (ev) => this.removeNotice(ev.target));
        window.addEventListener("hashchange", () => this.openFromHash());
        new ResizeObserver(() => this.reserveSpace()).observe(this.bannerEl);
        document.querySelectorAll("iframe[data-mcc-category]").forEach((el) => this.addNotice(el));
        this.update();
        this.openFromHash();
    }

    //--------------------------------------------------------------------------
    // Banner
    //--------------------------------------------------------------------------

    update() {
        const choice = this.api.getChoice();
        this.bannerEl.hidden = !!choice;
        // The link of the footer is not in every page: there must always be a way to change the choice.
        this.reopenEl.hidden = !choice || [...document.querySelectorAll(".o_mcc_open")].some(isShown);
        this.reserveSpace();
    }

    /**
     * Leaves room at the end of the page, so that the bar does not hide the footer.
     */
    reserveSpace() {
        const isBar = this.bannerEl.classList.contains("o_mcc_banner_bottom");
        const height = isBar && !this.bannerEl.hidden ? this.bannerEl.offsetHeight : 0;
        document.body.classList.toggle("o_mcc_has_bar", !!height);
        document.body.style.setProperty("--o-mcc-bar-height", `${height}px`);
    }

    save(categories, action) {
        this.closePanel();
        this.api.save(categories, action);
        this.statusEl.textContent = this.rootEl.querySelector(".o_mcc_saved_text").textContent;
    }

    //--------------------------------------------------------------------------
    // Panel
    //--------------------------------------------------------------------------

    getSwitches() {
        return [...this.panelEl.querySelectorAll("input[data-category]")];
    }

    openPanel() {
        if (this.panelEl.open) {
            return;
        }
        const choice = this.api.getChoice();
        for (const switchEl of this.getSwitches()) {
            switchEl.checked = !!choice?.categories.includes(switchEl.dataset.category);
        }
        const recordEl = this.panelEl.querySelector(".o_mcc_record");
        recordEl.hidden = !choice;
        if (choice) {
            recordEl.querySelector(".o_mcc_record_date").textContent = formatDate(
                new Date(choice.date * 1000)
            );
            recordEl.querySelector(".o_mcc_record_id").textContent = choice.id;
        }
        this.panelEl.showModal();
        this.panelEl.querySelector(".o_mcc_panel_body").scrollTop = 0;
    }

    closePanel() {
        if (this.panelEl.open) {
            this.panelEl.close();
        }
    }

    openFromHash() {
        if (window.location.hash === HASH) {
            // Without the hash, the same link works again after closing the panel.
            window.history.replaceState(
                window.history.state,
                "",
                window.location.pathname + window.location.search
            );
            this.openPanel();
        }
    }

    //--------------------------------------------------------------------------
    // Blocked content
    //--------------------------------------------------------------------------

    addNotice(iframeEl) {
        if (this.notices.has(iframeEl) || !iframeEl.isConnected || !iframeEl.dataset.mccCategory) {
            return;
        }
        const isTiny = Number(iframeEl.getAttribute("width") || 9) < 2 || iframeEl.style.display === "none";
        if (iframeEl.closest(SILENT_SELECTOR) || isTiny) {
            return;
        }
        const noticeEl = this.noticeTemplateEl.content.firstElementChild.cloneNode(true);
        let host = "";
        try {
            host = new URL(iframeEl.dataset.mccSrc, window.location.href).hostname;
        } catch {
            // Without a valid address there is no name to show.
        }
        noticeEl.querySelector(".o_mcc_notice_host").textContent = host.replace(/^www\./, "");
        noticeEl.classList.toggle("o_mcc_notice_fill", !!iframeEl.closest(FILL_SELECTOR));
        noticeEl.querySelector("[data-mcc-action='load']").addEventListener("click", () => {
            this.api.releaseFrame(iframeEl);
            iframeEl.focus();
        });
        noticeEl.querySelector("[data-mcc-action='panel']").addEventListener("click", () => this.openPanel());
        this.notices.set(iframeEl, noticeEl);
        iframeEl.classList.add("o_mcc_held");
        iframeEl.after(noticeEl);
    }

    removeNotice(iframeEl) {
        this.notices.get(iframeEl)?.remove();
        this.notices.delete(iframeEl);
        iframeEl.classList.remove("o_mcc_held");
    }

    //--------------------------------------------------------------------------
    // Handlers
    //--------------------------------------------------------------------------

    onRootClick(ev) {
        if (ev.target === this.panelEl) {
            // Click outside the panel, on its backdrop.
            this.closePanel();
            return;
        }
        const categories = this.getSwitches().map((switchEl) => switchEl.dataset.category);
        switch (ev.target.closest("[data-mcc-action]")?.dataset.mccAction) {
            case "accept":
                return this.save(categories, "accept");
            case "reject":
                return this.save([], "reject");
            case "save": {
                const isAccepted = (_category, i) => this.getSwitches()[i].checked;
                return this.save(categories.filter(isAccepted), "custom");
            }
            case "panel":
                return this.openPanel();
            case "close":
                return this.closePanel();
        }
    }

    onDocumentClick(ev) {
        // The last one is the link of Odoo to open its bar, which is hidden while this module is active.
        if (ev.target.closest?.(`.o_mcc_open, a[href$="${HASH}"], .o_cookies_bar_toggle`)) {
            ev.preventDefault();
            this.openPanel();
        }
    }
}

function startBanner() {
    const rootEl = document.querySelector(".o_mcc");
    if (rootEl && window.myndarisCookieConsent) {
        new ConsentBanner(rootEl, window.myndarisCookieConsent).start();
    }
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", startBanner);
} else {
    startBanner();
}
