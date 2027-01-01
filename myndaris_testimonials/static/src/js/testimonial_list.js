/** Long texts and slider of a list of testimonials. */
export class TestimonialList {
    /** @param {HTMLElement} el */
    constructor(el) {
        this.controller = new AbortController();
        const { signal } = this.controller;
        for (const buttonEl of el.querySelectorAll(".o_myndaris_testimonial_more")) {
            this.cutLongText(buttonEl, signal);
        }
        for (const sliderEl of el.querySelectorAll(".o_myndaris_testimonials_slider")) {
            this.startSlider(sliderEl, signal);
        }
    }

    destroy() {
        this.controller.abort();
        this.observer?.disconnect();
    }

    /** Only the texts that do not fit get the button to read the rest. */
    cutLongText(buttonEl, signal) {
        const textEl = buttonEl.previousElementSibling;
        textEl.classList.add("o_myndaris_testimonial_cut");
        if (textEl.scrollHeight <= textEl.clientHeight + 4) {
            textEl.classList.remove("o_myndaris_testimonial_cut");
            return;
        }
        buttonEl.hidden = false;
        buttonEl.addEventListener(
            "click",
            () => {
                textEl.classList.remove("o_myndaris_testimonial_cut");
                buttonEl.hidden = true;
                // The button that had the focus is no longer there.
                textEl.tabIndex = -1;
                textEl.focus({ preventScroll: true });
            },
            { signal }
        );
    }

    startSlider(sliderEl, signal) {
        const trackEl = sliderEl.querySelector(".o_myndaris_testimonials_track");
        const arrowsEl = sliderEl.querySelector(".o_myndaris_testimonials_arrows");
        const [previousEl, nextEl] = arrowsEl.querySelectorAll("button");
        const update = () => {
            const rest = trackEl.scrollWidth - trackEl.clientWidth;
            // In the languages that are written from right to left, the position is negative.
            const position = Math.abs(trackEl.scrollLeft);
            arrowsEl.hidden = rest <= 4;
            previousEl.disabled = position <= 4;
            nextEl.disabled = position >= rest - 4;
        };
        const isStill = window.matchMedia("(prefers-reduced-motion: reduce)");
        arrowsEl.addEventListener(
            "click",
            (ev) => {
                const buttonEl = ev.target.closest("button");
                if (buttonEl) {
                    const direction = getComputedStyle(trackEl).direction === "rtl" ? -1 : 1;
                    trackEl.scrollBy({
                        left: buttonEl.dataset.step * direction * trackEl.clientWidth,
                        behavior: isStill.matches ? "auto" : "smooth",
                    });
                }
            },
            { signal }
        );
        trackEl.addEventListener("scroll", update, { signal, passive: true });
        this.observer = new ResizeObserver(update);
        this.observer.observe(trackEl);
        update();
    }
}

/**
 * Ask the server for the content of a block of the website editor.
 *
 * @param {HTMLElement} el the block, with its options in data attributes
 * @returns {Promise<DocumentFragment|null>}
 */
export async function loadTestimonials(el) {
    const { design = "", tagIds = "[]", limit = "", order = "" } = el.dataset;
    let tags;
    try {
        tags = JSON.parse(tagIds).map((tag) => tag.id);
    } catch {
        tags = [];
    }
    const params = new URLSearchParams({ design, tags, limit, order });
    const response = await fetch(`/testimonials/block?${params}`);
    if (!response.ok) {
        return null;
    }
    const templateEl = document.createElement("template");
    // Rendered and escaped by the server.
    templateEl.innerHTML = await response.text();
    return templateEl.content;
}
