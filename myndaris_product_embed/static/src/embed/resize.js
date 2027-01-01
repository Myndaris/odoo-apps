/** @odoo-module ignore **/

// For the other websites: gives each frame of product cards the exact height that it needs.
(function () {
    "use strict";

    const TYPE = "myndaris_product_embed";
    const MAX_HEIGHT = 10000;

    function getFrames() {
        return Array.from(document.querySelectorAll('iframe[src*="/product-embed/"]'));
    }

    function onMessage(ev) {
        const height = ev.data?.type === TYPE && Number(ev.data.height);
        if (!(height > 0 && height <= MAX_HEIGHT)) {
            return;
        }
        const frame = getFrames().find((frame) => frame.contentWindow === ev.source);
        if (frame) {
            frame.style.height = `${height}px`;
        }
    }

    // The code can be several times in the same page.
    if (!window.myndarisProductEmbed) {
        window.myndarisProductEmbed = true;
        window.addEventListener("message", onMessage);
    }
    // The cards that arrived before this script are asked for their height again.
    for (const frame of getFrames()) {
        frame.contentWindow?.postMessage({ type: TYPE }, "*");
    }
})();
