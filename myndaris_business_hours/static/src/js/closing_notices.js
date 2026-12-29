/**
 * The server already decides which notices are visible when the page is loaded. This keeps them
 * right while the page stays open, or if Odoo or a proxy serves an older copy of it.
 *
 * It is not an Interaction because Odoo only starts those inside #wrapwrap, and the notices are
 * outside of it to stay above the headers that overlap the page.
 */
const MAX_DELAY = 60 * 60 * 1000;

function followDates(container) {
    let timer;

    const update = () => {
        clearTimeout(timer);
        const now = Date.now();
        const changes = [];
        const notices = [...container.querySelectorAll("[data-from]")];
        for (const notice of notices) {
            const from = notice.dataset.from * 1000;
            const until = notice.dataset.until * 1000;
            notice.classList.toggle("d-none", now < from || until <= now);
            changes.push(from, until);
        }
        container.classList.toggle(
            "d-none",
            notices.every((notice) => notice.classList.contains("d-none"))
        );
        const nextChanges = changes.map((time) => time - now).filter((delay) => delay > 0);
        if (nextChanges.length) {
            timer = setTimeout(update, Math.min(MAX_DELAY, ...nextChanges));
        }
    };

    update();
    // Timers stop while the device sleeps or the page is kept in the history of the browser.
    document.addEventListener("visibilitychange", update);
    window.addEventListener("pageshow", update);
}

function start() {
    document.querySelectorAll(".o_myndaris_closing_notices").forEach(followDates);
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
} else {
    start();
}
