// Show the results of the glossary while the visitor writes. Without this script, the search works with its button.

const WAIT = 200;

let timer;
let request;

async function search(form) {
    const results = document.querySelector(".o_myndaris_glossary_results");
    const text = form.elements.search.value.trim();
    const url = new URL(form.action);
    if (text) {
        url.searchParams.set("search", text);
    }
    request?.abort();
    request = new AbortController();
    const signal = request.signal;
    const partialUrl = new URL(url);
    partialUrl.searchParams.set("only_results", "1");
    try {
        const response = await fetch(partialUrl, { signal });
        if (!response.ok) {
            return;
        }
        const html = await response.text();
        if (!signal.aborted) {
            results.innerHTML = html;
            // Screen readers announce how many terms there are.
            form.querySelector("[role=status]").textContent =
                results.querySelector(".o_myndaris_glossary_count")?.textContent.trim() || "";
            window.history.replaceState(window.history.state, "", url);
        }
    } catch (error) {
        if (error.name !== "AbortError") {
            console.warn("The glossary could not be searched", error);
        }
    }
}

document.addEventListener("input", (ev) => {
    const form = ev.target.closest?.(".o_myndaris_glossary_search");
    if (form) {
        clearTimeout(timer);
        timer = setTimeout(() => search(form), WAIT);
    }
});
