/** @odoo-module **/

// Hide the dishes with the chosen allergens without loading the page again. Without JavaScript, the
// server does the same when the visitor presses "Apply".
const PAGE = ".o_mfs_allergens";

function applyFilter(page) {
    const chosen = [...page.querySelectorAll("input[name='without']:checked")];
    const ids = chosen.map((input) => input.value);
    const toggle = (selector, isShown) => page.querySelector(selector).classList.toggle("d-none", !isShown);
    let hidden = 0;
    let shown = 0;
    for (const group of page.querySelectorAll(".o_mfs_group")) {
        let left = 0;
        for (const dish of group.querySelectorAll(".o_mfs_item")) {
            const isHidden = (dish.dataset.allergens || "").split(" ").some((id) => ids.includes(id));
            dish.classList.toggle("d-none", isHidden);
            hidden += isHidden ? 1 : 0;
            left += isHidden ? 0 : 1;
        }
        group.classList.toggle("d-none", !left);
        shown += left;
    }
    page.querySelector(".o_mfs_hidden_count").textContent = hidden;
    page.querySelector(".o_mfs_hidden_names").textContent = chosen
        .map((input) => input.dataset.name)
        .join(", ");
    toggle(".o_mfs_notice", chosen.length);
    toggle(".o_mfs_show_all", chosen.length);
    toggle(".o_mfs_none", !shown);
}

function onChange(page) {
    applyFilter(page);
    // The address keeps the choice, to share it or to come back to it
    const url = new URL(window.location.href);
    url.searchParams.delete("without");
    for (const input of page.querySelectorAll("input[name='without']:checked")) {
        url.searchParams.append("without", input.value);
    }
    window.history.replaceState(window.history.state, "", url);
}

function start() {
    const page = document.querySelector(PAGE);
    if (!page?.querySelector(".o_mfs_filter")) {
        return;
    }
    page.addEventListener("change", (ev) => {
        if (ev.target.name === "without") {
            onChange(page);
        }
    });
    page.querySelector(".o_mfs_show_all").addEventListener("click", (ev) => {
        ev.preventDefault();
        for (const input of page.querySelectorAll("input[name='without']")) {
            input.checked = false;
        }
        onChange(page);
        page.querySelector("input[name='without']").focus();
    });
    // The visitor may have chosen something before this script was loaded
    applyFilter(page);
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
} else {
    start();
}
