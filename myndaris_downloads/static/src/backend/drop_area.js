/** Let people drop files from their computer on a part of the page. */
export class DropArea {
    /**
     * @param {HTMLElement} el
     * @param {string} text what people read while they drag the files
     * @param {(files: File[]) => void} onDrop
     */
    constructor(el, text, onDrop) {
        this.el = el;
        this.controller = new AbortController();
        const { signal } = this.controller;
        const isFile = (ev) => ev.dataTransfer?.types.includes("Files");
        el.dataset.myndarisDrop = text;
        el.addEventListener(
            "dragover",
            (ev) => {
                if (isFile(ev)) {
                    ev.preventDefault(); // Without this, the browser opens the file.
                    el.classList.add("o_myndaris_downloads_drop");
                }
            },
            { signal }
        );
        el.addEventListener(
            "dragleave",
            (ev) => {
                if (!el.contains(ev.relatedTarget)) {
                    this.hide();
                }
            },
            { signal }
        );
        el.addEventListener(
            "drop",
            (ev) => {
                this.hide();
                if (isFile(ev)) {
                    ev.preventDefault();
                    onDrop([...ev.dataTransfer.files]);
                }
            },
            { signal }
        );
    }

    hide() {
        this.el.classList.remove("o_myndaris_downloads_drop");
    }

    destroy() {
        this.hide();
        this.controller.abort();
    }
}
