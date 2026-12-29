/**
 * The server already decides whether the buttons are visible when the page is loaded. This keeps
 * them right while the page stays open, or if Odoo or a proxy serves an older copy of it.
 *
 * It is not an Interaction because it does not need anything from Odoo: the buttons are hidden while
 * the page is edited, and they stay in the page until it is closed.
 */
const MAX_DELAY = 60 * 60 * 1000;

function followSchedule(nav) {
    const intervals = JSON.parse(nav.dataset.openIntervals);
    let timer;

    const update = () => {
        clearTimeout(timer);
        const now = Date.now();
        const isOpen = intervals.some(([begin, end]) => begin * 1000 <= now && now < end * 1000);
        const items = [...nav.querySelectorAll("li")];
        for (const item of items) {
            item.classList.toggle("d-none", Boolean(item.dataset.scheduled) && !isOpen);
        }
        nav.classList.toggle(
            "d-none",
            items.every((item) => item.classList.contains("d-none"))
        );
        const nextChange = Math.min(
            MAX_DELAY,
            ...intervals
                .flat()
                .map((time) => time * 1000 - now)
                .filter((delay) => delay > 0)
        );
        timer = setTimeout(update, nextChange);
    };

    update();
    // Timers stop while the device sleeps or the page is kept in the history of the browser.
    document.addEventListener("visibilitychange", update);
    window.addEventListener("pageshow", update);
}

function start() {
    document
        .querySelectorAll(".o_myndaris_contact_buttons[data-open-intervals]")
        .forEach(followSchedule);
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
} else {
    start();
}
