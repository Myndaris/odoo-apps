// Counts the visit and the contacts saved, as totals of the day, and makes the Share and QR code buttons work.
// It stores nothing in the browser. Pages without data-card-id (preview, team) are not counted.
(function () {
    "use strict";

    const cardId = Number(document.body.dataset.cardId);

    function count(kind) {
        if (!cardId) {
            return;
        }
        fetch("/card/count", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ jsonrpc: "2.0", params: { card_id: cardId, kind } }),
            // The request ends even if the visitor has already left the page.
            keepalive: true,
        }).catch(() => {});
    }

    if (document.prerendering) {
        document.addEventListener("prerenderingchange", () => count("view"), { once: true });
    } else {
        count("view");
    }

    const saveButton = document.querySelector(".o_mbc_save");
    if (!saveButton) {
        // The page of a card that is switched off only has links.
        return;
    }
    saveButton.addEventListener("click", () => count("save"));

    const copiedText = document.querySelector(".o_mbc_copied span");
    async function share(ev) {
        const { title, url } = ev.currentTarget.dataset;
        if (navigator.share) {
            // Closing the menu of the phone without choosing anything is not an error.
            await navigator.share({ title, url }).catch(() => {});
            return;
        }
        if (navigator.clipboard) {
            await navigator.clipboard.writeText(url);
        } else {
            // Websites without https have no access to the clipboard: let the visitor copy it.
            window.prompt(title, url);
            return;
        }
        copiedText.hidden = false;
        setTimeout(() => (copiedText.hidden = true), 4000);
    }

    const dialog = document.querySelector(".o_mbc_dialog");
    document.querySelector(".o_mbc_share").addEventListener("click", share);
    document.querySelector(".o_mbc_show_qr").addEventListener("click", () => dialog.showModal());
    dialog.querySelector(".o_mbc_dialog_close").addEventListener("click", () => dialog.close());
    dialog.addEventListener("click", (ev) => {
        if (ev.target === dialog) {
            dialog.close();
        }
    });
    document.querySelector(".o_mbc_tools").hidden = false;
})();
