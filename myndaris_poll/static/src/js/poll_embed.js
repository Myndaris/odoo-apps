/** @odoo-module **/

import { PollWidget } from "./poll_widget";

async function start() {
    for (const el of document.querySelectorAll(".o_myndaris_poll")) {
        const widget = new PollWidget(el);
        await widget.load();
        widget.start();
    }
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
} else {
    start();
}
