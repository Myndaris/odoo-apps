import { patch } from "@web/core/utils/patch";
import { BackgroundVideo } from "@website/interactions/video/background_video";

patch(BackgroundVideo.prototype, {
    /**
     * When all the cookies are accepted, Odoo sets again the address of every
     * background video, even if it was not blocked. With this module that would
     * load it twice, or fail if the video is not in the page yet: consent_head.js
     * already loads it when its category is accepted.
     *
     * @override
     */
    setup() {
        super.setup(...arguments);
        if (window.myndarisCookieConsent) {
            delete this.dynamicContent._document?.["t-on-optionalCookiesAccepted.once"];
        }
    },
});
