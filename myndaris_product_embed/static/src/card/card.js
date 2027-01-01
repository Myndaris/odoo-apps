/** @odoo-module ignore **/

// Tells the page around the frame how tall the cards are. Nothing else is sent and nothing is stored.
(function () {
    "use strict";

    const content = document.querySelector(".o_mpe");
    if (!content || window.parent === window) {
        return;
    }

    function sendHeight() {
        const height = Math.ceil(content.getBoundingClientRect().height);
        window.parent.postMessage({ type: "myndaris_product_embed", height }, "*");
    }

    new ResizeObserver(sendHeight).observe(content);
    window.addEventListener("message", (ev) => {
        if (ev.source === window.parent && ev.data?.type === "myndaris_product_embed") {
            sendHeight();
        }
    });
})();
