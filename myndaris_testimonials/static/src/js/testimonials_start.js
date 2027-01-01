import { loadJS } from "@web/core/assets";
import publicWidget from "@web/legacy/js/public/public_widget";
import { session } from "@web/session";
import { ReCaptcha } from "@google_recaptcha/js/recaptcha";
import { TestimonialForm } from "./testimonial_form";
import { TestimonialList, loadTestimonials } from "./testimonial_list";

publicWidget.registry.MyndarisTestimonialsPage = publicWidget.Widget.extend({
    selector: ".o_myndaris_testimonials_page",

    /**
     * @override
     */
    start() {
        this.list = new TestimonialList(this.el);
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        this.list?.destroy();
        this._super(...arguments);
    },
});

publicWidget.registry.MyndarisTestimonialForm = publicWidget.Widget.extend({
    selector: ".o_myndaris_testimonials_form_page:has(.o_myndaris_testimonial_form)",

    /**
     * @override
     */
    start() {
        this.form = new TestimonialForm(this.el);
        this.formEl = this.el.querySelector(".o_myndaris_testimonial_form");
        if (this.formEl.dataset.captcha) {
            this._startCaptcha();
        }
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        this.form?.destroy();
        this._super(...arguments);
    },

    //--------------------------------------------------------------------------
    // Private
    //--------------------------------------------------------------------------

    /**
     * Use the captcha that the company has activated in the settings of Odoo.
     *
     * @private
     */
    _startCaptcha() {
        const { captcha } = this.formEl.dataset;
        if (session.recaptcha_public_key) {
            const recaptcha = new ReCaptcha();
            recaptcha.loadLibs().catch(() => {});
            this.formEl.addEventListener("submit", async (ev) => {
                ev.preventDefault();
                let result = {};
                try {
                    result = await recaptcha.getToken(captcha);
                } catch {
                    // The browser has blocked it: the server will explain it.
                }
                const inputEl = document.createElement("input");
                inputEl.type = "hidden";
                inputEl.name = "recaptcha_token_response";
                inputEl.value = result.token || "";
                this.formEl.append(inputEl);
                this.formEl.submit();
            });
        }
        if (session.turnstile_site_key) {
            const boxEl = document.createElement("div");
            boxEl.className = "cf-turnstile mb-3";
            boxEl.dataset.sitekey = session.turnstile_site_key;
            boxEl.dataset.action = captcha;
            boxEl.dataset.responseFieldName = "turnstile_captcha";
            this.formEl.querySelector("button[type=submit]").before(boxEl);
            loadJS("https://challenges.cloudflare.com/turnstile/v0/api.js").catch(() => {});
        }
    },
});

/** The block of the website editor. It asks for the testimonials on every visit, so that it is always up to date. */
publicWidget.registry.MyndarisTestimonialsBlock = publicWidget.Widget.extend({
    selector: ".s_myndaris_testimonials",
    disabledInEditableMode: false,

    /**
     * @override
     */
    async willStart() {
        await this._super(...arguments);
        try {
            this.content = await loadTestimonials(this.el);
        } catch {
            // Without the testimonials, the rest of the page still works.
        }
    },
    /**
     * @override
     */
    start() {
        this.slotEl = this.el.querySelector(".o_myndaris_testimonials_slot");
        if (this.slotEl && this.content) {
            this._changeContent(() => {
                this.slotEl.replaceChildren(...this.content.childNodes);
                this.list = new TestimonialList(this.slotEl);
                // Its title makes no sense without testimonials. Those who can edit the page always receive a help text.
                this.el.hidden = !this.slotEl.firstElementChild;
            });
        }
        return this._super(...arguments);
    },
    /**
     * @override
     */
    destroy() {
        this.list?.destroy();
        this._changeContent(() => {
            // The editor only saves which testimonials to show, not their content.
            this.slotEl?.replaceChildren();
            this.el.hidden = false;
        });
        this._super(...arguments);
    },

    //--------------------------------------------------------------------------
    // Private
    //--------------------------------------------------------------------------

    /**
     * Change the block without adding a step to the history of the editor.
     *
     * @private
     * @param {Function} change
     */
    _changeContent(change) {
        this.options.wysiwyg?.odooEditor.observerUnactive("myndaris_testimonials");
        change();
        this.options.wysiwyg?.odooEditor.observerActive("myndaris_testimonials");
    },
});
