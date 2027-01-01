const COUNTER_DURATION = 1400;

/** Animated counter, share links and forms of the pages of a petition. */
export class PetitionPage {
    /** @param {HTMLElement} el */
    constructor(el) {
        this.controller = new AbortController();
        this.observers = [];
        const { signal } = this.controller;

        // The bar with the button to sign is only useful while the form is not on the screen.
        const barEl = el.querySelector(".o_myndaris_petition_bar");
        const asideEl = el.querySelector(".o_myndaris_petition_aside");
        if (barEl && asideEl) {
            this.observe(asideEl, (isVisible) => barEl.classList.toggle("o_myndaris_petition_bar_hidden", isVisible));
        }

        for (const buttonEl of el.querySelectorAll(".o_myndaris_petition_copy")) {
            buttonEl.addEventListener("click", () => this.copyLink(buttonEl, el), { signal });
        }

        for (const formEl of el.querySelectorAll(".o_myndaris_petition_form")) {
            const submitEl = formEl.querySelector("button[type=submit]");
            // A second click would send a second email.
            formEl.addEventListener("submit", () => (submitEl.disabled = true), { signal });
            // The browser can bring the page back as it was.
            window.addEventListener("pageshow", () => (submitEl.disabled = false), { signal });
        }
        el.querySelector(".is-invalid")?.focus();

        const counterEl = el.querySelector(".o_myndaris_petition_counter");
        if (counterEl && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
            this.prepareCounter(counterEl);
        }
    }

    destroy() {
        this.controller.abort();
        this.observers.forEach((observer) => observer.disconnect());
        cancelAnimationFrame(this.frame);
        this.finishCounter?.();
    }

    /** Call the function when the element enters or leaves the screen. */
    observe(el, callback) {
        const observer = new IntersectionObserver((entries) => callback(entries.at(-1).isIntersecting));
        observer.observe(el);
        this.observers.push(observer);
    }

    /** Count from 0 to the number, which is already in the page, the first time that it is seen. */
    prepareCounter(counterEl) {
        const numberEl = counterEl.querySelector(".o_myndaris_petition_number");
        const progressEl = counterEl.querySelector(".progress-bar");
        const total = Number(numberEl.dataset.count);
        const text = numberEl.textContent;
        const width = progressEl?.style.width;
        if (!total) {
            return;
        }
        const setProgress = (ratio, content) => {
            numberEl.textContent = content;
            if (progressEl) {
                progressEl.style.width = `calc(${width} * ${ratio})`;
            }
        };
        // At the end, exactly what the server has written.
        this.finishCounter = () => setProgress(1, text);
        // Odoo writes some languages in a way that browsers do not know, such as sr@latin.
        const lang = document.documentElement.lang.split("@")[0] || undefined;
        const format = new Intl.NumberFormat(lang, { useGrouping: "always" });
        let start;
        const step = (now) => {
            start ??= now;
            const time = Math.min((now - start) / COUNTER_DURATION, 1);
            if (time === 1) {
                this.finishCounter();
                return;
            }
            const ratio = 1 - Math.pow(1 - time, 3);
            setProgress(ratio, format.format(Math.round(total * ratio)));
            this.frame = requestAnimationFrame(step);
        };
        this.observe(counterEl, (isVisible) => {
            if (isVisible && !this.frame) {
                this.frame = requestAnimationFrame(step);
            }
        });
    }

    async copyLink(buttonEl, el) {
        let result = "done";
        try {
            await navigator.clipboard.writeText(buttonEl.dataset.url);
        } catch {
            result = "failed"; // Without permission or in a page without HTTPS.
        }
        for (const messageEl of el.querySelectorAll("[data-copy]")) {
            messageEl.classList.toggle("d-none", messageEl.dataset.copy !== result);
        }
    }
}
