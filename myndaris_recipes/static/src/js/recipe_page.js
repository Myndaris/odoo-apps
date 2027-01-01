import { CookingMode } from "@myndaris_recipes/js/cooking_mode";
import { formatQuantity } from "@myndaris_recipes/js/quantity";

// The server sends them disabled, because they do nothing until this script is loaded.
const CONTROLS = [
    ".o_myndaris_recipe_cook",
    ".o_myndaris_recipe_print",
    ".o_myndaris_recipe_less",
    ".o_myndaris_recipe_more",
    ".o_myndaris_recipe_copy",
    "#myndaris_recipe_servings",
].join();

/** Servings calculator and buttons of the page of a recipe. */
export class RecipePage {
    /** @param {HTMLElement} el */
    constructor(el) {
        this.el = el;
        this.controller = new AbortController();
        this.servings = Number(el.dataset.servings);
        this.input = el.querySelector("#myndaris_recipe_servings");
        this.quantities = [...el.querySelectorAll(".o_myndaris_recipe_quantity")].map((quantityEl) => ({
            el: quantityEl,
            original: quantityEl.innerHTML,
        }));
        this.on(".o_myndaris_recipe_less", "click", () => this.setServings(this.current - 1));
        this.on(".o_myndaris_recipe_more", "click", () => this.setServings(this.current + 1));
        this.on(".o_myndaris_recipe_reset", "click", () => {
            this.setServings(this.servings);
            this.input.focus();
        });
        this.on("#myndaris_recipe_servings", "input", () => this.recalculate());
        this.on("#myndaris_recipe_servings", "change", () => this.setServings(this.current));
        this.on(".o_myndaris_recipe_print", "click", () => window.print());
        this.on(".o_myndaris_recipe_copy", "click", (ev) => this.copyLink(ev.currentTarget));

        const dialog = el.querySelector(".o_myndaris_cooking");
        if (dialog) {
            this.cookingMode = new CookingMode(dialog, el, this.controller.signal);
            this.on(".o_myndaris_recipe_cook", "click", () => this.cookingMode.open());
        }
        this.toggleControls(true);
    }

    destroy() {
        this.toggleControls(false);
        this.controller.abort();
        this.cookingMode?.destroy();
        if (this.input) {
            this.setServings(this.servings);
        }
    }

    toggleControls(isReady) {
        for (const el of this.el.querySelectorAll(CONTROLS)) {
            el.disabled = !isReady;
        }
    }

    on(selector, type, handler) {
        this.el.querySelector(selector)?.addEventListener(type, handler, { signal: this.controller.signal });
    }

    /** Servings in the box, or those of the recipe if it is empty or it is not a valid number. */
    get current() {
        const value = Math.round(Number(this.input.value));
        return value >= 1 && value <= 999 ? value : this.servings;
    }

    setServings(value) {
        this.input.value = Math.min(Math.max(value, 1), 999);
        this.recalculate();
    }

    recalculate() {
        const servings = this.current;
        const isScaled = servings !== this.servings;
        const lang = document.documentElement.lang || undefined;
        for (const { el, original } of this.quantities) {
            if (!isScaled) {
                el.innerHTML = original;
                continue;
            }
            const { quantity, fractions, one, many } = el.dataset;
            const value = (Number(quantity) * servings) / this.servings;
            const unit = value > 1 ? many : one;
            el.textContent = [formatQuantity(value, Boolean(fractions), lang), unit].filter(Boolean).join(" ");
        }
        this.el.querySelector(".o_myndaris_recipe_scaled").classList.toggle("d-none", !isScaled);
        this.el.querySelector(".o_myndaris_recipe_servings_print").textContent = servings;
    }

    async copyLink(button) {
        let result = "done";
        try {
            await navigator.clipboard.writeText(button.dataset.url);
        } catch {
            result = "failed"; // Without permission or in a page without HTTPS.
        }
        for (const el of this.el.querySelectorAll("[data-copy]")) {
            el.classList.toggle("d-none", el.dataset.copy !== result);
        }
    }
}

/** Apply the filters of the list as soon as one is chosen, without the empty ones in the address. */
export class RecipeFilters {
    /** @param {HTMLFormElement} form */
    constructor(form) {
        this.controller = new AbortController();
        const { signal } = this.controller;
        form.addEventListener("change", (ev) => ev.target.matches("select") && form.requestSubmit(), { signal });
        form.addEventListener(
            "formdata",
            (ev) => {
                for (const [key, value] of [...ev.formData.entries()]) {
                    if (!value.trim()) {
                        ev.formData.delete(key);
                    }
                }
            },
            { signal }
        );
    }

    destroy() {
        this.controller.abort();
    }
}
