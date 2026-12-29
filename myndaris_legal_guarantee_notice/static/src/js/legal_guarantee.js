/**
 * Opens the legal guarantee notice and the full GARAN label over the page, on the first click.
 *
 * It does not use `data-bs-toggle` because Bootstrap would close the cookies bar, which is another
 * dialog. Without this script the links still work: they open the notice or the label as a page.
 */
function fillGaranModal(modalEl, linkEl) {
    const { name, description } = linkEl.dataset;
    const labelEl = document.createElement("img");
    labelEl.src = linkEl.href;
    labelEl.alt = description;
    labelEl.width = 1122;
    labelEl.height = 1181;
    const fullEl = modalEl.querySelector(".o_myndaris_garan_full");
    fullEl.href = linkEl.href;
    fullEl.replaceChildren(labelEl);
    modalEl.querySelector(".modal-title").textContent = name;
    modalEl.querySelector(".o_myndaris_garan_description").textContent = description;
}

function onClick(ev) {
    const linkEl = ev.target.closest?.("a[data-myndaris-guarantee-modal]");
    if (
        !linkEl ||
        ev.defaultPrevented ||
        ev.ctrlKey ||
        ev.metaKey ||
        ev.shiftKey ||
        ev.altKey ||
        document.body.classList.contains("editor_enable")
    ) {
        return;
    }
    const modalEl = document.getElementById(linkEl.dataset.myndarisGuaranteeModal);
    if (!modalEl || !window.Modal) {
        return;
    }
    ev.preventDefault();
    if (modalEl.id === "o_myndaris_garan_modal") {
        fillGaranModal(modalEl, linkEl);
    }
    modalEl.addEventListener("hidden.bs.modal", () => linkEl.focus(), { once: true });
    window.Modal.getOrCreateInstance(modalEl).show(linkEl);
}

document.addEventListener("click", onClick);
