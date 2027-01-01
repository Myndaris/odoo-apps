/** Photo, permissions and private link of the form to write a testimonial. */
export class TestimonialForm {
    /** @param {HTMLElement} el the page of the form */
    constructor(el) {
        this.controller = new AbortController();
        const { signal } = this.controller;
        this.formEl = el.querySelector(".o_myndaris_testimonial_form");
        this.photoEl = this.formEl.querySelector("[name=photo]");
        this.allowPhotoEl = this.formEl.querySelector("[name=can_use_photo]");
        this.removePhotoEl = this.formEl.querySelector("[name=remove_photo]");
        this.previewEl = this.formEl.querySelector(".o_myndaris_testimonial_preview");
        this.savedPhoto = this.previewEl.getAttribute("src");

        this.photoEl.addEventListener("change", () => this.showPhoto(), { signal });
        this.removePhotoEl?.addEventListener("change", () => this.showPhoto(), { signal });
        // Before the captcha of Odoo, which sends the form by itself.
        this.formEl.addEventListener("submit", (ev) => this.onSubmit(ev), { signal, capture: true });
        const submitEl = this.formEl.querySelector("button[type=submit]");
        // The browser can bring the page back as it was when the form was sent.
        window.addEventListener("pageshow", (ev) => (submitEl.disabled &&= !ev.persisted), { signal });
        el.querySelector(".o_myndaris_testimonial_copy")?.addEventListener(
            "click",
            () => this.copyLink(el),
            { signal }
        );
        this.formEl.querySelector(".is-invalid, .alert-danger")?.focus();
    }

    destroy() {
        this.controller.abort();
        URL.revokeObjectURL(this.photoUrl);
    }

    /** The server checks it too: here the visitor knows it before sending a big file. */
    isPhotoValid() {
        const file = this.photoEl.files[0];
        return (
            !file ||
            (file.size <= this.formEl.dataset.maxPhotoSize &&
                this.photoEl.accept.split(",").includes(file.type))
        );
    }

    showPhoto() {
        URL.revokeObjectURL(this.photoUrl);
        this.photoUrl = undefined;
        const file = this.photoEl.files[0];
        const isValid = this.isPhotoValid();
        this.photoEl.classList.toggle("is-invalid", !isValid);
        if (file && isValid) {
            this.photoUrl = URL.createObjectURL(file);
        }
        const src = this.photoUrl || (!this.removePhotoEl?.checked && this.savedPhoto);
        this.previewEl.hidden = !src;
        if (src) {
            this.previewEl.src = src;
        }
    }

    onSubmit(ev) {
        const hasPhoto = !!(this.photoEl.files.length || (this.savedPhoto && !this.removePhotoEl?.checked));
        const needsPermission = hasPhoto && !this.allowPhotoEl.checked;
        this.allowPhotoEl.classList.toggle("is-invalid", needsPermission);
        if (!this.isPhotoValid() || needsPermission) {
            ev.preventDefault();
            ev.stopImmediatePropagation();
            (needsPermission ? this.allowPhotoEl : this.photoEl).focus();
            return;
        }
        // A second click would send it again. Later, because the captcha of Odoo looks at the button.
        setTimeout(() => (this.formEl.querySelector("button[type=submit]").disabled = true));
    }

    async copyLink(el) {
        const inputEl = el.querySelector("#testimonial_private_link");
        let result = "done";
        try {
            await navigator.clipboard.writeText(inputEl.value);
        } catch {
            result = "failed"; // Without permission or in a page without HTTPS.
            inputEl.select();
        }
        for (const messageEl of el.querySelectorAll("[data-copy]")) {
            messageEl.classList.toggle("d-none", messageEl.dataset.copy !== result);
        }
    }
}
