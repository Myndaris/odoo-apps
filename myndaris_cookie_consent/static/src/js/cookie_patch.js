import { cookie } from "@web/core/browser/cookie";
import { patch } from "@web/core/utils/patch";
// Loaded first because it adds the method that is patched here.
import "@website/js/http_cookie";

patch(cookie, {
    /**
     * Odoo only has one type of "optional" cookies, mostly to know the campaign
     * that brought the visitor: they need the consent for marketing.
     *
     * @override
     */
    isAllowedCookie(type) {
        if (type === "optional" && window.myndarisCookieConsent) {
            return window.myndarisCookieConsent.hasConsent("marketing");
        }
        return super.isAllowedCookie(...arguments);
    },
});
