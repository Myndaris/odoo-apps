/** Show the results while the visitor writes. Without JavaScript, the form and its button do the same. */
export class DownloadsSearch {
    /** @param {HTMLElement} el the page of the downloads */
    constructor(el) {
        this.controller = new AbortController();
        const { signal } = this.controller;
        this.resultsEl = el.querySelector("#myndaris_downloads_results");
        this.formEl = el.querySelector(".o_myndaris_downloads_filters");
        if (!this.formEl) {
            return;
        }
        this.formEl.classList.add("o_myndaris_downloads_instant");
        this.formEl.addEventListener(
            "input",
            (ev) => {
                clearTimeout(this.timeout);
                this.timeout = setTimeout(() => this.update(), ev.target.matches("select") ? 0 : 250);
            },
            { signal }
        );
        this.formEl.addEventListener(
            "submit",
            (ev) => {
                ev.preventDefault();
                clearTimeout(this.timeout);
                this.update();
            },
            { signal }
        );
    }

    destroy() {
        clearTimeout(this.timeout);
        this.request?.abort();
        this.controller.abort();
        this.formEl?.classList.remove("o_myndaris_downloads_instant");
    }

    async update() {
        const url = new URL(this.formEl.action);
        for (const [name, value] of new FormData(this.formEl)) {
            if (value.trim()) {
                url.searchParams.set(name, value.trim());
            }
        }
        this.request?.abort();
        this.request = new AbortController();
        const { signal } = this.request;
        this.resultsEl.setAttribute("aria-busy", "true");
        try {
            const response = await fetch(url, { signal });
            const pageEl = new DOMParser().parseFromString(await response.text(), "text/html");
            const resultsEl = pageEl.querySelector("#myndaris_downloads_results");
            if (!response.ok || !resultsEl) {
                throw new Error("There are no results in the answer");
            }
            this.resultsEl.replaceChildren(...resultsEl.childNodes);
            // Going back from a document returns to the same results.
            history.replaceState(history.state, "", url);
            this.resultsEl.removeAttribute("aria-busy");
        } catch {
            if (!signal.aborted) {
                window.location.assign(url);
            }
        }
    }
}
