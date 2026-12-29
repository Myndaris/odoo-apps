import publicRootData from "@web/legacy/js/public/public_root";

// Time for the widgets that do not need the blocked script to finish.
const DELAY = 1000;

publicRootData.PublicRoot.include({
    /**
     * Odoo waits for all the widgets of the page before it repeats the clicks made
     * while the page was loading. The ones that need a script of another website,
     * such as the map of Google, do not finish until its category is accepted: the
     * buttons of the page must not wait for them. The widgets go on when the script
     * is loaded.
     *
     * @override
     */
    _startWidgets() {
        const started = this._super(...arguments);
        const scriptHeld = window.myndarisCookieConsent?.scriptHeld;
        if (!scriptHeld) {
            return started;
        }
        const delayed = scriptHeld.then(() => new Promise((resolve) => setTimeout(resolve, DELAY)));
        return Promise.race([started, delayed]);
    },
});
