// Adds one to the total of views or clicks of the day. It stores nothing in the browser, and the
// links work the same without it. Pages without data-page-id (preview, team) are not counted.
(function () {
    "use strict";

    const pageId = Number(document.body.dataset.pageId);
    if (!pageId) {
        return;
    }

    function count(linkId) {
        fetch("/links/count", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ jsonrpc: "2.0", params: { page_id: pageId, link_id: linkId } }),
            // The request ends even if the visitor has already left the page.
            keepalive: true,
        }).catch(() => {});
    }

    function onClick(ev) {
        const link = ev.target.closest("a[data-link-id]");
        const isMainOrMiddleButton = ev.type === "click" || ev.button === 1;
        if (link && isMainOrMiddleButton) {
            count(Number(link.dataset.linkId));
        }
    }

    document.addEventListener("click", onClick);
    document.addEventListener("auxclick", onClick);
    if (document.prerendering) {
        document.addEventListener("prerenderingchange", () => count(), { once: true });
    } else {
        count();
    }
})();
