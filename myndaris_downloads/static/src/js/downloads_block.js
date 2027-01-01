/** Return the numbers of the records that the website editor has saved in a data attribute. */
function getIds(text) {
    try {
        return JSON.parse(text || "[]").map((item) => item.id);
    } catch {
        return [];
    }
}

/**
 * Ask the server for the documents of a block of the website editor.
 *
 * @param {HTMLElement} el the block, with its options in data attributes
 * @returns {Promise<DocumentFragment|null>}
 */
export async function loadDownloads(el) {
    const { source, categoryIds, documentIds, design = "", limit = "" } = el.dataset;
    const params = new URLSearchParams({ design, limit });
    if (source === "documents") {
        params.set("documents", getIds(documentIds));
    } else {
        params.set("categories", getIds(categoryIds));
    }
    const response = await fetch(`/downloads/block?${params}`);
    if (!response.ok) {
        return null;
    }
    const templateEl = document.createElement("template");
    // Rendered and escaped by the server.
    templateEl.innerHTML = await response.text();
    return templateEl.content;
}
