/**
 * The server already decides whether the notice is visible when the page is loaded. This keeps it
 * right while the page stays open, or if a proxy serves an older copy of it. The style sheet hides
 * the buttons to buy while the notice of a closed shop is visible.
 */
const MAX_DELAY = 60 * 60 * 1000;

function followHoliday(notice) {
    const start = parseInt(notice.dataset.start);
    const end = parseInt(notice.dataset.end);
    let timer;

    const update = () => {
        clearTimeout(timer);
        const now = Date.now();
        notice.classList.toggle("d-none", now < start || now >= end);
        if (now < end) {
            timer = setTimeout(update, Math.min(MAX_DELAY, (now < start ? start : end) - now));
        }
    };

    update();
    // Timers stop while the device sleeps or the page is kept in the history of the browser.
    document.addEventListener("visibilitychange", update);
    window.addEventListener("pageshow", update);
}

function start() {
    document.querySelectorAll(".o_myndaris_vacation[data-start]").forEach(followHoliday);
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
} else {
    start();
}
