// Show the definition of the glossary links on hover, on focus and with the first tap of a finger.
// Without this script, the links work and the browser shows the definition as their title.

const LINK = ".o_myndaris_glossary_link";
const TOOLTIP_ID = "o_myndaris_glossary_tooltip";
const MARGIN = 8;
const HIDE_DELAY = 200;

const definitions = new WeakMap();
let tooltip;
let currentLink;
let hideTimer;
let lastPointer;

function getLink(target) {
    return target instanceof Element ? target.closest(LINK) : null;
}

function getDefinition(link) {
    if (link.title) {
        definitions.set(link, link.title);
        link.removeAttribute("title"); // The browser would show it too.
    }
    return definitions.get(link);
}

function place() {
    const link = currentLink.getBoundingClientRect();
    const box = tooltip.getBoundingClientRect();
    const width = document.documentElement.clientWidth;
    const center = link.left + link.width / 2;
    const left = Math.min(Math.max(center - box.width / 2, MARGIN), width - box.width - MARGIN);
    const above = link.top - box.height - MARGIN;
    tooltip.classList.toggle("o_below", above < MARGIN);
    tooltip.style.left = `${Math.max(left, MARGIN)}px`;
    tooltip.style.top = `${above < MARGIN ? link.bottom + MARGIN : above}px`;
    tooltip.style.setProperty("--myndaris-glossary-arrow", `${center - Math.max(left, MARGIN)}px`);
}

function show(link) {
    clearTimeout(hideTimer);
    if (link === currentLink) {
        return true;
    }
    const definition = getDefinition(link);
    if (!definition) {
        return false;
    }
    hide();
    tooltip ??= createTooltip();
    tooltip.textContent = definition;
    document.body.append(tooltip);
    currentLink = link;
    link.setAttribute("aria-describedby", TOOLTIP_ID);
    place();
    return true;
}

function hide() {
    clearTimeout(hideTimer);
    if (currentLink) {
        currentLink.removeAttribute("aria-describedby");
        currentLink = null;
        tooltip.remove();
    }
}

function hideSoon() {
    // Time to move the pointer to the definition, for example to select it.
    clearTimeout(hideTimer);
    hideTimer = setTimeout(hide, HIDE_DELAY);
}

function createTooltip() {
    const element = document.createElement("div");
    element.id = TOOLTIP_ID;
    element.className = "o_myndaris_glossary_tooltip";
    element.setAttribute("role", "tooltip");
    element.addEventListener("pointerenter", () => clearTimeout(hideTimer));
    element.addEventListener("pointerleave", hideSoon);
    element.addEventListener("click", () => lastPointer === "touch" && currentLink.click());
    return element;
}

document.addEventListener("pointerover", (ev) => {
    const link = ev.pointerType === "touch" ? null : getLink(ev.target);
    if (link) {
        show(link);
    }
});
document.addEventListener("pointerout", (ev) => {
    if (ev.pointerType !== "touch" && getLink(ev.target) && getLink(ev.target) === currentLink) {
        hideSoon();
    }
});
document.addEventListener("focusin", (ev) => {
    const link = getLink(ev.target);
    if (link && link.matches(":focus-visible")) {
        show(link);
    }
});
document.addEventListener("focusout", (ev) => {
    if (getLink(ev.target) && !lastPointer) {
        hide();
    }
});
document.addEventListener("keydown", (ev) => {
    lastPointer = null;
    if (ev.key === "Escape") {
        hide();
    }
});
document.addEventListener("pointerdown", (ev) => {
    lastPointer = ev.pointerType;
    if (currentLink && !getLink(ev.target) && !tooltip.contains(ev.target)) {
        hide();
    }
});
// There is no hover on a phone: the first tap shows the definition, and a second one on the word or on the
// definition opens the page.
document.addEventListener("click", (ev) => {
    const link = getLink(ev.target);
    if (link && lastPointer === "touch" && link !== currentLink && show(link)) {
        ev.preventDefault();
    }
});
for (const event of ["scroll", "resize"]) {
    window.addEventListener(event, () => currentLink && place(), { capture: true, passive: true });
}
