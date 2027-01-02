/** @odoo-module **/

import { rpc } from '@web/core/network/rpc';

/**
 * Keeps the dispatch messages true while the page is open. The server calculates the dates and how
 * many seconds are left. This script only counts them, so the clock of the visitor does not matter,
 * and asks for another message when the current one is no longer true.
 */
const SLOT = '.o_myndaris_dt_slot';
const MESSAGE = '.o_myndaris_dt[data-dt-expiry]';
// Seconds. A bigger difference means a wrong clock or an old copy of the page.
const MAX_DIFFERENCE = 60;
const MAX_CLOCK_JUMP = 5;
// Without an answer of the server, each wait is twice as long as the previous one.
const FIRST_WAIT = 5;
const MAX_WAIT = 300;

const messages = new WeakMap();
const updatingSlots = new WeakSet();
let clockDifference;

/** Seconds since the page was opened, which do not depend on the clock of the visitor. */
function now() {
    return performance.now() / 1000;
}

function getClockDifference() {
    return Date.now() / 1000 - now();
}

/**
 * @param {HTMLElement} message
 * @param {number} start - when it left the server
 * @param {boolean} isPageLoad - the page may be a copy kept by the browser or by a proxy
 */
function addMessage(message, start, isPageLoad) {
    const data = message.dataset;
    const serverDifference = parseInt(data.dtNow) - start;
    const isOld =
        isPageLoad && Math.abs(getClockDifference() - serverDifference) > MAX_DIFFERENCE;
    const state = {
        expiry: isOld ? 0 : start + parseInt(data.dtExpiry),
        cutoff: start + parseInt(data.dtCutoff),
        units: JSON.parse(data.dtUnits),
    };
    // A number that changes every second is also movement.
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
        state.units = state.units.filter(([size]) => size > 1);
    }
    messages.set(message, state);
}

/** The same format as `_format_countdown` in the server. */
function formatCountdown(seconds, units) {
    const smallest = units[units.length - 1][0];
    let left = Math.max(Math.floor(seconds), smallest);
    const parts = [];
    for (const [size, label] of units) {
        const value = Math.floor(left / size);
        left %= size;
        if (value || parts.length || size === smallest) {
            parts.push(`${value}\u00a0${label}`);
        }
    }
    return parts.join(' ');
}

/**
 * Shows another message, or nothing.
 *
 * @param {HTMLElement} slot
 * @param {string} html - from the server
 */
export function replaceDispatchMessage(slot, html) {
    const parsed = new DOMParser().parseFromString(html, 'text/html');
    slot.replaceChildren(...parsed.body.childNodes);
}

/** Tells screen readers about the new message, once. */
function announce(slot) {
    const status = document.createElement('span');
    status.className = 'visually-hidden';
    status.setAttribute('role', 'status');
    const text = slot.textContent.replace(/\s+/g, ' ').trim();
    slot.append(status);
    setTimeout(() => (status.textContent = text), 100);
    setTimeout(() => status.remove(), 5000);
}

async function updateSlot(slot, message) {
    if (updatingSlots.has(slot)) {
        return;
    }
    updatingSlots.add(slot);
    const { dtTemplate, dtProduct, dtQuantity } = message.dataset;
    let html;
    try {
        html = await rpc('/myndaris_dispatch_timer/message', {
            product_template_id: dtTemplate,
            product_id: dtProduct,
            quantity: dtQuantity,
        });
    } catch {
        // Until there is an answer, nothing is better than a promise that is no longer true.
        message.classList.add('d-none');
        const state = messages.get(message);
        state.wait = Math.min(state.wait * 2 || FIRST_WAIT, MAX_WAIT);
        state.expiry = now() + state.wait;
        return;
    } finally {
        updatingSlots.delete(slot);
    }
    // The visitor can have chosen another variant in the meantime.
    if (slot.contains(message)) {
        replaceDispatchMessage(slot, html);
        if (html) {
            announce(slot);
        }
    }
}

function update(isPageLoad = false) {
    if (document.body.classList.contains('editor_enable')) {
        return;
    }
    // The device slept, or somebody changed its clock.
    const difference = getClockDifference();
    const hasJumped = Math.abs(difference - clockDifference) > MAX_CLOCK_JUMP;
    clockDifference = difference;

    for (const slot of document.querySelectorAll(SLOT)) {
        const message = slot.querySelector(MESSAGE);
        if (!message) {
            continue;
        }
        if (!messages.has(message)) {
            const [navigation] = performance.getEntriesByType('navigation');
            const start = isPageLoad && navigation ? navigation.responseStart / 1000 : now();
            addMessage(message, start, isPageLoad);
        }
        const state = messages.get(message);
        if (hasJumped) {
            state.expiry = 0;
        }
        if (now() >= state.expiry) {
            updateSlot(slot, message);
            continue;
        }
        const text = formatCountdown(state.cutoff - now(), state.units);
        for (const countdown of message.querySelectorAll('.o_myndaris_dt_countdown')) {
            if (countdown.textContent !== text) {
                countdown.textContent = text;
            }
        }
    }
}

/** Asks again, without more waiting, for the messages that did not arrive. */
function retry() {
    for (const message of document.querySelectorAll(MESSAGE)) {
        const state = messages.get(message);
        if (state?.wait) {
            state.expiry = 0;
        }
    }
    update();
}

function start() {
    // The message of the cart can appear when the cart changes.
    if (!document.querySelector(`${SLOT}, .js_cart_lines`)) {
        return;
    }
    clockDifference = getClockDifference();
    update(true);
    setInterval(update, 1000);
    // Timers stop in the pages that are hidden.
    document.addEventListener('visibilitychange', () => update());
    window.addEventListener('online', retry);
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start, { once: true });
} else {
    start();
}
