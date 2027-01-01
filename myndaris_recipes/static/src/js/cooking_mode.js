import { ScreenLock } from "@myndaris_recipes/js/wake_lock";

function formatTime(seconds) {
    const pad = (number) => String(number).padStart(2, "0");
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor(seconds / 60) % 60;
    return `${hours ? `${hours}:${pad(minutes)}` : minutes}:${pad(seconds % 60)}`;
}

/** Full screen with one step at a time, the ingredients at hand, timers and the screen always on. */
export class CookingMode {
    /**
     * @param {HTMLDialogElement} dialog
     * @param {HTMLElement} recipe
     * @param {AbortSignal} signal
     */
    constructor(dialog, recipe, signal) {
        this.dialog = dialog;
        this.recipe = recipe;
        this.steps = [...recipe.querySelectorAll(".o_myndaris_recipe_step")];
        this.index = 0;
        this.timers = [];
        this.lock = new ScreenLock((isOn) => {
            for (const el of dialog.querySelectorAll("[data-screen]")) {
                el.classList.toggle("d-none", (el.dataset.screen === "on") !== isOn);
            }
        });
        this.list = this.find("list");
        this.ingredients = this.find("ingredients");
        const on = (name, handler) => this.find(name)?.addEventListener("click", handler, { signal });
        on("close", () => dialog.close());
        on("previous", () => this.show(this.index - 1));
        on("next", () => (this.isLast ? dialog.close() : this.show(this.index + 1)));
        on("list", () => this.toggleIngredients());
        on("timer", () => this.startTimer());
        dialog.addEventListener("close", () => this.lock.stop(), { signal });
        dialog.addEventListener("keydown", (ev) => this.onKeydown(ev), { signal });
    }

    find(name) {
        return this.dialog.querySelector(`.o_myndaris_cooking_${name}`);
    }

    get isLast() {
        return this.index === this.steps.length - 1;
    }

    open() {
        this.copyIngredients();
        this.toggleIngredients(false);
        this.dialog.showModal();
        this.lock.start();
        this.show(this.index);
        this.find("next").focus();
    }

    destroy() {
        clearInterval(this.interval);
        this.dialog.close();
        this.lock.stop();
        this.sound?.close();
    }

    show(index) {
        this.index = Math.min(Math.max(index, 0), this.steps.length - 1);
        const step = this.steps[this.index];
        const text = this.find("text");
        text.replaceChildren(
            ...[...step.querySelectorAll("h3, .o_myndaris_recipe_step_text, img")].map((el) => el.cloneNode(true))
        );
        this.dialog.querySelector("[data-step=current]").textContent = this.index + 1;
        this.find("progress").firstElementChild.style.width = `${((this.index + 1) / this.steps.length) * 100}%`;
        this.find("previous").disabled = this.index === 0;
        for (const el of this.dialog.querySelectorAll("[data-next]")) {
            el.classList.toggle("d-none", (el.dataset.next === "end") !== this.isLast);
        }
        const timer = this.find("timer");
        const minutes = Number(step.dataset.timer) || 0;
        timer.classList.toggle("d-none", !minutes);
        timer.querySelector("span").textContent = formatTime(minutes * 60);
        this.find("main").scrollTop = 0;
    }

    onKeydown(ev) {
        if (ev.target.closest(".o_myndaris_cooking_ingredients")) {
            return;
        }
        if (ev.key === "ArrowRight" && !this.isLast) {
            this.show(this.index + 1);
        } else if (ev.key === "ArrowLeft") {
            this.show(this.index - 1);
        }
    }

    //--------------------------------------------------------------------------
    // Ingredients
    //--------------------------------------------------------------------------

    /** Copy the ingredients as they are now in the page: with the quantities of the chosen servings. */
    copyIngredients() {
        this.ingredients.replaceChildren();
        for (const group of this.recipe.querySelectorAll(".o_myndaris_recipe_group")) {
            const title = group.querySelector("h3");
            const list = document.createElement("ul");
            for (const label of group.querySelectorAll("label")) {
                const item = document.createElement("li");
                item.append(...[...label.childNodes].map((node) => node.cloneNode(true)));
                list.append(item);
            }
            this.ingredients.append(...(title ? [title.cloneNode(true)] : []), list);
        }
    }

    toggleIngredients(isOpen = this.ingredients.classList.contains("d-none")) {
        this.ingredients.classList.toggle("d-none", !isOpen);
        this.list?.classList.toggle("active", isOpen);
        this.list?.setAttribute("aria-expanded", isOpen);
    }

    //--------------------------------------------------------------------------
    // Timers
    //--------------------------------------------------------------------------

    startTimer() {
        // Browsers only allow sounds after a click: the timer is started with one.
        this.sound ||= window.AudioContext ? new AudioContext() : null;
        const el = this.find("timer_item").content.firstElementChild.cloneNode(true);
        const index = this.index;
        el.querySelector("[data-timer=step]").textContent = index + 1;
        const timer = { el, index, end: Date.now() + Number(this.steps[index].dataset.timer) * 60000 };
        el.querySelector("button").addEventListener("click", () => {
            this.timers = this.timers.filter((other) => other !== timer);
            el.remove();
            this.updateTimers();
        });
        this.timers.push(timer);
        this.find("timers").append(el);
        this.updateTimers();
    }

    updateTimers() {
        for (const timer of this.timers.filter((timer) => !timer.isDone)) {
            const left = Math.max(0, Math.ceil((timer.end - Date.now()) / 1000));
            timer.el.querySelector("[data-timer=left]").textContent = formatTime(left);
            if (!left) {
                this.finishTimer(timer);
            }
        }
        clearInterval(this.interval);
        if (this.timers.some((timer) => !timer.isDone)) {
            this.interval = setInterval(() => this.updateTimers(), 500);
        }
    }

    finishTimer(timer) {
        timer.isDone = true;
        if (!this.dialog.open) {
            this.index = timer.index;
            this.open();
        }
        timer.el.classList.add("o_myndaris_cooking_timer_done");
        timer.el.querySelector("[data-timer=left]").classList.add("d-none");
        const end = timer.el.querySelector("[data-timer=end]");
        end.textContent = this.dialog.querySelector("[data-text=time-up]").textContent;
        end.classList.remove("d-none");
        navigator.vibrate?.([400, 200, 400]);
        this.beep();
    }

    beep() {
        if (!this.sound) {
            return;
        }
        const now = this.sound.currentTime;
        for (let i = 0; i < 6; i++) {
            const oscillator = this.sound.createOscillator();
            const volume = this.sound.createGain();
            oscillator.frequency.value = 880;
            volume.gain.setValueAtTime(0.25, now + i * 0.5);
            volume.gain.exponentialRampToValueAtTime(0.001, now + i * 0.5 + 0.3);
            oscillator.connect(volume).connect(this.sound.destination);
            oscillator.start(now + i * 0.5);
            oscillator.stop(now + i * 0.5 + 0.3);
        }
    }
}
