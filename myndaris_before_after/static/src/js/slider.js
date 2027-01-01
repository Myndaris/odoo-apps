const POSITION = "--o_myndaris_ba_position";
const DEFAULT_POSITION = 50;
const KEYBOARD_STEP = 5;
// Pixels that the finger or the mouse moves before it counts as dragging.
const DRAG_THRESHOLD = 4;
// Pixels that a finger can tremble in a tap.
const TAP_TOLERANCE = 10;
// Milliseconds of soft movement when the handle goes to a distant point.
const EASE_TIME = 200;

/**
 * Two photos of the same size, one over the other, with a handle that shows more of one or the other.
 * The position goes from 0 (only the photo of after) to 100 (only the photo of before).
 */
export class BeforeAfterSlider {
    /**
     * @param {HTMLElement} el the comparison
     */
    constructor(el) {
        this.el = el;
        this.stageEl = el.querySelector(".o_myndaris_ba_stage");
        this.handleEl = el.querySelector(".o_myndaris_ba_handle");
        this.beforeLabelEl = el.querySelector(".o_myndaris_ba_label_before");
        this.afterLabelEl = el.querySelector(".o_myndaris_ba_label_after");
        this.isVertical = el.classList.contains("o_myndaris_ba_vertical");
        this.isRtl = !this.isVertical && getComputedStyle(el).direction === "rtl";
        this.followsMouse = el.classList.contains("o_myndaris_ba_hover");
        this.initialPosition = el.style.getPropertyValue(POSITION);
        this.drag = null;
        this.easeUntil = 0;
    }

    mount() {
        if (!this.stageEl || !this.handleEl) {
            return;
        }
        this.inputEl = this.createInput();
        this.handleEl.before(this.inputEl);

        this.abortController = new AbortController();
        const { signal } = this.abortController;
        this.inputEl.addEventListener("input", () => this.move(Number(this.inputEl.value), true), { signal });
        this.inputEl.addEventListener("keydown", this.onKeydown.bind(this), { signal });
        this.inputEl.addEventListener("blur", () => this.showFocus(), { signal });
        for (const type of ["pointerenter", "pointerdown", "pointermove", "pointerup", "pointercancel"]) {
            this.stageEl.addEventListener(type, this[`on${type}`].bind(this), { signal });
        }
        // The mouse neither selects the texts nor drags the photos, and the keys work after a click.
        this.stageEl.addEventListener(
            "mousedown",
            (ev) => {
                ev.preventDefault();
                this.inputEl.classList.add("o_myndaris_ba_range_mouse");
                this.inputEl.focus({ preventScroll: true });
            },
            { signal }
        );
        this.stageEl.addEventListener("dragstart", (ev) => ev.preventDefault(), { signal });
        // A photo can have a link: dragging must not open it.
        this.stageEl.addEventListener(
            "click",
            (ev) => {
                // The Enter key also clicks on a link, but without a pointer.
                if (this.hasDragged && ev.detail) {
                    ev.preventDefault();
                }
                this.hasDragged = false;
            },
            { capture: true, signal }
        );
        for (const labelEl of [this.beforeLabelEl, this.afterLabelEl]) {
            labelEl?.classList.toggle("o_myndaris_ba_blank", !this.getName(labelEl));
        }
        this.resizeObserver = new ResizeObserver(() => this.updateLabels());
        this.resizeObserver.observe(this.stageEl);

        const position = parseFloat(this.initialPosition);
        this.move(Number.isFinite(position) ? position : DEFAULT_POSITION);
    }

    /**
     * Leave the comparison as it was, because the website editor saves what it finds.
     */
    destroy() {
        if (!this.inputEl) {
            return;
        }
        this.abortController.abort();
        this.resizeObserver.disconnect();
        this.inputEl.remove();
        this.el.classList.remove("o_myndaris_ba_smooth");
        this.beforeLabelEl?.classList.remove("o_myndaris_ba_out", "o_myndaris_ba_blank");
        this.afterLabelEl?.classList.remove("o_myndaris_ba_out", "o_myndaris_ba_blank");
        this.el.style.setProperty(POSITION, this.initialPosition);
    }

    /**
     * A real range field is what the screen readers of computers and phones handle best.
     */
    createInput() {
        const inputEl = document.createElement("input");
        inputEl.type = "range";
        inputEl.className = "o_myndaris_ba_range";
        inputEl.min = 0;
        inputEl.max = 100;
        inputEl.step = KEYBOARD_STEP;
        const photoEl = this.stageEl.querySelector(".o_myndaris_ba_after");
        const labels = [this.getName(this.beforeLabelEl), this.getName(this.afterLabelEl)].filter(Boolean).join(" / ");
        inputEl.setAttribute("aria-label", [labels, photoEl?.alt].filter(Boolean).join(": "));
        if (this.isVertical) {
            inputEl.setAttribute("aria-orientation", "vertical");
        }
        return inputEl;
    }

    /**
     * The text of a label, also when the labels are hidden.
     */
    getName(labelEl) {
        return labelEl?.textContent.trim() || "";
    }

    /**
     * Show the photo of before up to this position.
     *
     * @param {number} position
     * @param {boolean} [smooth]
     */
    move(position, smooth = false) {
        this.position = Math.min(100, Math.max(0, position));
        this.el.classList.toggle("o_myndaris_ba_smooth", smooth);
        this.el.style.setProperty(POSITION, `${Math.round(this.position * 100) / 100}%`);
        this.inputEl.value = this.position;
        const before = Math.round(this.position);
        const parts = [
            `${this.getName(this.beforeLabelEl)} ${before}%`,
            `${this.getName(this.afterLabelEl)} ${100 - before}%`,
        ];
        this.inputEl.setAttribute("aria-valuetext", parts.map((part) => part.trim()).join(", "));
        this.updateLabels();
    }

    /**
     * Hide each label when its photo is no longer under it.
     */
    updateLabels() {
        for (const labelEl of [this.beforeLabelEl, this.afterLabelEl]) {
            if (!labelEl) {
                continue;
            }
            const { left, top, right, bottom } = labelEl.getBoundingClientRect();
            const edges = [
                this.getPosition({ clientX: left, clientY: top }),
                this.getPosition({ clientX: right, clientY: bottom }),
            ];
            labelEl.classList.toggle(
                "o_myndaris_ba_out",
                labelEl === this.beforeLabelEl
                    ? this.position < Math.max(...edges)
                    : this.position > Math.min(...edges)
            );
        }
    }

    /**
     * @param {{clientX: number, clientY: number}} point
     * @returns {number} the position of the handle that matches a point of the window
     */
    getPosition({ clientX, clientY }) {
        const { left, top, width, height } = this.stageEl.getBoundingClientRect();
        if (this.isVertical) {
            return ((clientY - top) / (height || 1)) * 100;
        }
        const position = ((clientX - left) / (width || 1)) * 100;
        return this.isRtl ? 100 - position : position;
    }

    /**
     * After a click the handle has the focus, but it is marked only for those who use the keyboard.
     */
    showFocus() {
        this.inputEl.classList.remove("o_myndaris_ba_range_mouse");
    }

    onKeydown(ev) {
        this.showFocus();
        // In a vertical comparison the handle goes where the arrow points.
        const direction = { ArrowDown: 1, ArrowUp: -1 }[ev.key];
        if (this.isVertical && direction) {
            ev.preventDefault();
            this.move(this.position + direction * KEYBOARD_STEP, true);
        }
    }

    onpointerenter(ev) {
        if (!this.drag) {
            this.easeUntil = ev.timeStamp + EASE_TIME;
        }
    }

    onpointerdown(ev) {
        if (!ev.isPrimary || ev.button) {
            return;
        }
        const isOnHandle = this.handleEl.contains(ev.target);
        this.hasDragged = false;
        this.drag = {
            pointerId: ev.pointerId,
            x: ev.clientX,
            y: ev.clientY,
            isOnHandle,
            // With the finger, wait to know whether the visitor wants to move the handle or the page.
            isActive: ev.pointerType !== "touch",
            offset: isOnHandle ? this.position - this.getPosition(ev) : 0,
        };
        this.easeUntil = isOnHandle ? 0 : ev.timeStamp + EASE_TIME;
        if (this.drag.isActive && !isOnHandle) {
            this.move(this.getPosition(ev), true);
        }
    }

    onpointermove(ev) {
        // The button was released outside of the photo: nobody told this block.
        if (this.drag?.pointerId === ev.pointerId && ev.pointerType !== "touch" && !ev.buttons) {
            this.drag = null;
            this.easeUntil = ev.timeStamp + EASE_TIME;
        }
        const { drag } = this;
        if (!drag) {
            if (this.followsMouse && ev.pointerType === "mouse") {
                this.move(this.getPosition(ev), ev.timeStamp < this.easeUntil);
            }
            return;
        }
        if (ev.pointerId !== drag.pointerId) {
            return;
        }
        if (!this.hasDragged) {
            const distance = Math.abs(this.isVertical ? ev.clientY - drag.y : ev.clientX - drag.x);
            if (distance < DRAG_THRESHOLD) {
                return;
            }
            if (!drag.isActive) {
                if (this.isVertical && !drag.isOnHandle) {
                    this.drag = null;
                    return;
                }
                drag.isActive = true;
                this.easeUntil = drag.isOnHandle ? 0 : ev.timeStamp + EASE_TIME;
            }
            this.hasDragged = true;
            this.stageEl.setPointerCapture(ev.pointerId);
        }
        this.move(this.getPosition(ev) + drag.offset, ev.timeStamp < this.easeUntil);
    }

    onpointerup(ev) {
        const { drag } = this;
        if (!drag || ev.pointerId !== drag.pointerId) {
            return;
        }
        this.drag = null;
        const isTap = Math.hypot(ev.clientX - drag.x, ev.clientY - drag.y) < TAP_TOLERANCE;
        if (isTap && !drag.isActive && !drag.isOnHandle) {
            this.move(this.getPosition(ev), true);
        }
    }

    onpointercancel() {
        this.drag = null;
    }
}
