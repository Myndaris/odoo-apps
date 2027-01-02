import { drawPage, loadPdf } from "./flipbook_pdf";

const ZOOMS = [1, 1.5, 2, 3];
// With less room than this, the book shows one page.
const TWO_PAGES_WIDTH = 640;
// Phones and tablets cannot draw on a bigger canvas.
const MAX_CANVAS_PIXELS = 16_000_000;
// Pages on each side of the ones on the screen that are kept in memory.
const KEPT_PAGES = 5;
const THUMB_WIDTH = 84;
// In bytes. The files from this size are loaded in parts.
const BIG_FILE_SIZE = 4 * 1024 ** 2;
// A little more than the animation of the style sheet, in case the browser does not tell when it ends.
const TURN_TIME = 1000;
// In pixels, what each arrow key moves the page when it is enlarged.
const KEY_SCROLL = 60;

/** Show a PDF as a book. The HTML of the viewer comes from the server with the buttons disabled. */
export class FlipbookViewer {
    /**
     * @param {HTMLElement} el
     * @param {Object} [options]
     * @param {boolean} [options.isPage] it is the main content of its page, so the page number goes in the address and
     *      the arrow keys work anywhere
     */
    constructor(el, { isPage = false } = {}) {
        this.el = el;
        this.isPage = isPage;
        this.options = JSON.parse(el.dataset.options);
        this.direction = this.options.rtl ? -1 : 1;
        const find = (name) => el.querySelector(`.o_myndaris_flipbook_${name}`);
        this.mainEl = find("main");
        this.stageEl = find("stage");
        this.bookEl = find("book");
        this.thumbsEl = find("thumbs");
        this.messageEl = find("message");
        this.statusEl = find("status");
        this.inputEl = el.querySelector(".o_myndaris_flipbook_goto input");
        this.sheets = new Map();
        this.thumbQueue = new Set();
        this.zoom = 1;
        this.drawId = 0;
        this.controller = new AbortController();
    }

    //--------------------------------------------------------------------------
    // Start and end
    //--------------------------------------------------------------------------

    async start() {
        try {
            if (!this.isPage) {
                await this.waitUntilNear();
            }
            await this.openFile().pdf;
            // The cover can have another size, such as in the files that already have the pages in pairs.
            const sample = await this.pdf.getPage(Math.min(2, this.pdf.numPages));
            const { width, height } = sample.getViewport({ scale: 1 });
            this.ratio = width / height;
        } catch (error) {
            this.fail(error);
            return;
        }
        if (this.isDestroyed) {
            return;
        }
        this.buildBook();
        this.addListeners();
        this.layout();
        this.goTo((this.isPage && this.getHashPage()) || 1, { isFirst: true });
        await this.drawing;
        if (!this.isDestroyed) {
            this.el.classList.add("o_myndaris_flipbook_ready");
            this.countVisit();
        }
    }

    destroy() {
        this.isDestroyed = true;
        this.controller.abort();
        this.resizeObserver?.disconnect();
        this.thumbObserver?.disconnect();
        clearTimeout(this.turnTimeout);
        clearTimeout(this.messageTimeout);
        cancelAnimationFrame(this.resizeFrame);
        this.stopWaiting?.();
        this.setFull(false);
        this.closeFile();
        // Leave it as it came from the server.
        this.el.classList.remove("o_myndaris_flipbook_ready");
        this.bookEl.replaceChildren();
        this.thumbsEl.replaceChildren();
        this.thumbsEl.hidden = true;
        this.mainEl.style.height = "";
    }

    /** Open the file, or open it again after a problem: PDF.js does not ask twice for the parts of it that failed. */
    openFile() {
        this.closeFile();
        const file = { hasProblem: false };
        // It is rejected when a page cannot be loaded. The others may be waiting for the same part of the file.
        file.problem = new Promise((resolve, reject) => {
            file.reportProblem = (error) => {
                file.hasProblem = true;
                reject(error);
            };
        });
        file.problem.catch(() => {});
        const load = async () => {
            file.task = await loadPdf({
                url: new URL(this.options.pdf, location.href).href,
                // One request is better than many for the files that are not big.
                disableRange: this.options.size < BIG_FILE_SIZE,
            });
            if (this.isDestroyed) {
                file.task.destroy();
                throw new Error("Closed");
            }
            this.pdf = await file.task.promise;
            return this.pdf;
        };
        file.pdf = load();
        this.file = file;
        return file;
    }

    closeFile() {
        // Nobody waits for it, and it could fail because of something that was still loading.
        this.file?.task?.destroy().catch(() => {});
    }

    getFile() {
        return this.file.hasProblem ? this.openFile() : this.file;
    }

    fail(error) {
        if (this.isDestroyed) {
            return;
        }
        console.warn("The flipbook could not be opened.", error);
        this.el.classList.add("o_myndaris_flipbook_failed");
        this.el.querySelector(".o_myndaris_flipbook_error").hidden = false;
    }

    /** A block far below does not load its book until the visitor is near it. */
    waitUntilNear() {
        return new Promise((resolve) => {
            const observer = new IntersectionObserver(
                (entries) => entries.some((entry) => entry.isIntersecting) && this.stopWaiting(),
                { rootMargin: "300px" }
            );
            this.stopWaiting = () => {
                observer.disconnect();
                resolve();
            };
            observer.observe(this.el);
        }).then(() => {
            if (this.isDestroyed) {
                throw new Error("Closed");
            }
        });
    }

    buildBook() {
        this.startEl = this.createEl("div", "side o_myndaris_flipbook_side_start");
        this.endEl = this.createEl("div", "side o_myndaris_flipbook_side_end");
        this.bookEl.dir = this.options.rtl ? "rtl" : "ltr";
        this.bookEl.style.setProperty("--o-flipbook-direction", this.direction);
        this.bookEl.replaceChildren(this.startEl, this.endEl);
        for (const buttonEl of this.el.querySelectorAll("button, input")) {
            buttonEl.disabled = false;
        }
        this.el.querySelector(".o_myndaris_flipbook_goto span").textContent = `/ ${this.pdf.numPages}`;
        this.stageEl.tabIndex = 0;
        this.stageEl.setAttribute("role", "group");
        this.stageEl.setAttribute("aria-label", this.el.getAttribute("aria-label"));
    }

    addListeners() {
        const { signal } = this.controller;
        const on = (target, type, listener) =>
            target.addEventListener(type, listener.bind(this), { signal });
        on(this.el, "click", this.onClick);
        on(this.el, "keydown", this.onKeydown);
        on(this.el.querySelector("form"), "submit", this.onSubmit);
        on(this.inputEl, "change", this.onSubmit);
        on(this.inputEl, "focus", () => this.inputEl.select());
        on(this.stageEl, "pointerdown", this.onPointerDown);
        on(this.stageEl, "pointermove", this.onPointerMove);
        on(this.stageEl, "pointerup", this.onPointerUp);
        on(this.stageEl, "pointercancel", () => (this.pointer = null));
        on(document, "fullscreenchange", () => this.setFull(document.fullscreenElement === this.el));
        if (this.isPage) {
            on(document, "keydown", (ev) => !this.el.contains(ev.target) && this.onKeydown(ev, true));
            on(window, "hashchange", () => this.getHashPage() && this.goTo(this.getHashPage()));
        }
        this.resizeObserver = new ResizeObserver(() => {
            cancelAnimationFrame(this.resizeFrame);
            this.resizeFrame = requestAnimationFrame(() => this.onResize());
        });
        this.resizeObserver.observe(this.mainEl);
    }

    /** Only the total of each day is saved. */
    countVisit() {
        const body = new URLSearchParams({ csrf_token: odoo.csrf_token });
        fetch(this.options.visit, { method: "POST", body }).catch(() => {});
    }

    //--------------------------------------------------------------------------
    // Pages
    //--------------------------------------------------------------------------

    /** Return the pages that are seen together with this one. The cover is alone, as in a book. */
    getSpread(page) {
        if (!this.isDouble) {
            return { start: null, end: page, first: page, last: page };
        }
        if (page === 1) {
            return { start: null, end: 1, first: 1, last: 1 };
        }
        const start = page - (page % 2);
        const end = start < this.pdf.numPages ? start + 1 : null;
        return { start, end, first: start, last: end || start };
    }

    getHashPage() {
        const page = parseInt(location.hash.match(/^#page=(\d{1,6})$/)?.[1]);
        return page && Math.min(Math.max(page, 1), this.pdf.numPages);
    }

    /** Go to the next pages (1) or to the previous ones (-1). */
    move(step) {
        this.goTo(step > 0 ? this.spread.last + 1 : this.spread.first - 1);
    }

    goTo(page, { isFirst = false } = {}) {
        if (!(page >= 1 && page <= this.pdf.numPages)) {
            this.update();
            return;
        }
        this.page = page;
        const spread = this.getSpread(page);
        if (isFirst || spread.first !== this.spread.first) {
            this.finishTurn();
            const from = this.spread;
            this.spread = spread;
            this.stageEl.scrollTop = 0;
            if (isFirst || this.isReduced()) {
                this.place();
            } else {
                this.turn(from, spread);
            }
            this.drawing = this.draw();
        }
        this.update();
        if (this.isPage && !isFirst) {
            const hash = this.page > 1 ? `#page=${this.page}` : "";
            history.replaceState(history.state, "", location.pathname + location.search + hash);
        }
    }

    isReduced() {
        return matchMedia("(prefers-reduced-motion: reduce)").matches;
    }

    /** Put the pages in their place, without animation. */
    place() {
        this.fill(this.startEl, this.spread.start);
        this.fill(this.endEl, this.spread.end);
        this.moveBook();
    }

    /** A cover alone, and the last page, are in the middle. */
    moveBook() {
        this.bookEl.classList.toggle("o_myndaris_flipbook_first", this.isDouble && !this.spread.start);
        this.bookEl.classList.toggle("o_myndaris_flipbook_last", this.isDouble && !this.spread.end);
    }

    fill(el, page) {
        el.replaceChildren(...(page ? [this.getSheet(page).el] : []));
        el.classList.toggle("o_myndaris_flipbook_empty", !page);
    }

    /** Turn a leaf that has a page on each side. The pages that stay, or that were below, are already in place. */
    turn(from, to) {
        const isForward = to.first > from.first;
        const leafEl = this.createEl("div", "leaf");
        const frontEl = this.createEl("div", "face o_myndaris_flipbook_front");
        const backEl = this.createEl("div", "face o_myndaris_flipbook_back");
        leafEl.append(frontEl, backEl);
        if (isForward) {
            this.fill(frontEl, from.end);
            this.fill(backEl, to.start);
            this.fill(this.startEl, from.start);
            this.fill(this.endEl, to.end);
        } else if (this.isDouble) {
            this.fill(frontEl, from.start);
            this.fill(backEl, to.end);
            this.fill(this.startEl, to.start);
            this.fill(this.endEl, from.end);
        } else {
            this.fill(frontEl, to.end);
            this.fill(this.endEl, from.end);
        }
        leafEl.classList.add(
            `o_myndaris_flipbook_${isForward ? "forward" : "backward"}${this.isDouble ? "" : "_single"}`
        );
        this.bookEl.append(leafEl);
        this.leafEl = leafEl;
        this.moveBook();
        leafEl.addEventListener("animationend", (ev) => ev.target === leafEl && this.finishTurn());
        this.turnTimeout = setTimeout(() => this.finishTurn(), TURN_TIME);
    }

    finishTurn() {
        if (this.leafEl) {
            clearTimeout(this.turnTimeout);
            this.leafEl.remove();
            this.leafEl = null;
            this.place();
            this.forget();
        }
    }

    //--------------------------------------------------------------------------
    // Size
    //--------------------------------------------------------------------------

    onResize() {
        const { clientWidth, clientHeight } = this.mainEl;
        // On phones the height of the window changes while scrolling, and the book must not move then.
        if (clientWidth !== this.size.width || (this.isFull && clientHeight !== this.size.height)) {
            this.relayout();
        }
    }

    relayout() {
        this.layout();
        this.spread = this.getSpread(this.page);
        this.place();
        this.update();
        this.drawing = this.draw();
    }

    /** Decide the size of the pages and how many there are. */
    layout() {
        this.finishTurn();
        const width = this.mainEl.clientWidth;
        const isWide = width >= TWO_PAGES_WIDTH;
        const wantsDouble =
            this.options.layout === "double" || (this.options.layout === "auto" && this.ratio < 1);
        this.isDouble = isWide && wantsDouble && this.pdf.numPages > 1;
        const [marginX, marginY] = isWide ? [64, 28] : [14, 14];
        const maxHeight = this.isFull
            ? this.mainEl.clientHeight
            : Math.min(Math.max(window.innerHeight * 0.72, 380), 1000);
        const height = Math.max(
            80,
            Math.min(
                maxHeight - 2 * marginY,
                (width - 2 * marginX) / (this.isDouble ? 2 : 1) / this.ratio
            )
        );
        this.pageHeight = Math.floor(height * this.zoom);
        this.pageWidth = Math.floor(height * this.ratio * this.zoom);
        this.bookEl.style.width = `${this.pageWidth * (this.isDouble ? 2 : 1)}px`;
        this.bookEl.style.height = `${this.pageHeight}px`;
        // A leaf looks bigger as it rises towards the reader. This is the nearest point of view that keeps it inside
        // the margin around the book.
        this.bookEl.style.perspective = `${Math.ceil(this.pageWidth * (1 + this.pageHeight / (2 * marginY)))}px`;
        this.stageEl.style.padding = `${marginY}px ${this.zoom > 1 ? 14 : marginX}px`;
        this.mainEl.style.height = this.isFull ? "" : `${Math.round(height) + 2 * marginY}px`;
        this.el.classList.toggle("o_myndaris_flipbook_double", this.isDouble);
        this.el.classList.toggle("o_myndaris_flipbook_wide", isWide);
        this.el.classList.toggle("o_myndaris_flipbook_zoomed", this.zoom > 1);
        this.size = { width, height: this.mainEl.clientHeight };
    }

    changeZoom(step) {
        const zoom = ZOOMS[ZOOMS.indexOf(this.zoom) + step];
        if (!zoom) {
            return;
        }
        const el = this.stageEl;
        // Keep in the middle what the reader was looking at.
        const x = (el.scrollLeft + el.clientWidth / 2) / el.scrollWidth;
        const y = (el.scrollTop + el.clientHeight / 2) / el.scrollHeight;
        this.zoom = zoom;
        this.relayout();
        el.scrollLeft = x * el.scrollWidth - el.clientWidth / 2;
        el.scrollTop = y * el.scrollHeight - el.clientHeight / 2;
    }

    async toggleFull() {
        if (this.isFull) {
            if (document.fullscreenElement) {
                await document.exitFullscreen();
            } else {
                this.setFull(false);
            }
        } else if (document.fullscreenEnabled) {
            await this.el.requestFullscreen().catch(() => this.setFull(true));
        } else {
            // iPhones only have full screen for videos: the book fills the window instead.
            this.setFull(true);
        }
    }

    setFull(isFull) {
        if (Boolean(this.isFull) === isFull) {
            return;
        }
        this.isFull = isFull;
        const isWindow = isFull && !document.fullscreenElement;
        this.el.classList.toggle("o_myndaris_flipbook_full", isFull);
        this.el.classList.toggle("o_myndaris_flipbook_window", isWindow);
        document.documentElement.classList.toggle("o_myndaris_flipbook_no_scroll", isWindow);
        this.getButton("full").setAttribute("aria-pressed", isFull);
        if (!this.isDestroyed) {
            this.relayout();
        }
    }

    //--------------------------------------------------------------------------
    // Drawing
    //--------------------------------------------------------------------------

    /** Draw the pages on the screen. Nobody has to wait for the ones next to them, which are drawn afterwards. */
    async draw() {
        const drawId = ++this.drawId;
        const { start, end } = this.spread;
        await Promise.all([start, end].filter(Boolean).map((page) => this.drawSheet(page)));
        this.drawNext(drawId);
    }

    /** Draw the pages next to the ones on the screen, which are the most probable to be read. */
    async drawNext(drawId) {
        const { first, last } = this.spread;
        const next = this.isDouble ? [last + 1, last + 2, first - 1, first - 2] : [last + 1, first - 1];
        for (const page of this.zoom > 1 ? [] : next) {
            if (drawId !== this.drawId || this.isDestroyed || this.file.hasProblem) {
                return;
            }
            if (page >= 1 && page <= this.pdf.numPages) {
                await this.drawSheet(page);
            }
        }
        if (drawId === this.drawId && !this.leafEl) {
            this.forget();
        }
    }

    /** Free the memory of the pages that are far away. */
    forget() {
        for (const [page, sheet] of this.sheets) {
            if (page < this.spread.first - KEPT_PAGES || page > this.spread.last + KEPT_PAGES) {
                sheet.size = null;
                sheet.task?.cancel();
                sheet.el.querySelectorAll("canvas").forEach((canvas) => (canvas.width = 0));
                this.sheets.delete(page);
            }
        }
    }

    getSheet(page) {
        if (!this.sheets.has(page)) {
            const el = this.createEl("div", "sheet");
            el.setAttribute("role", "group");
            el.setAttribute("aria-label", this.getLabel("page", page));
            this.sheets.set(page, { el });
        }
        return this.sheets.get(page);
    }

    drawSheet(page) {
        const sheet = this.getSheet(page);
        const size = `${this.pageWidth}x${this.pageHeight}`;
        if (sheet.size !== size) {
            sheet.size = size;
            sheet.task?.cancel();
            sheet.drawing = this.tryToRender(sheet, page, size);
        }
        return sheet.drawing;
    }

    async tryToRender(sheet, page, size) {
        const file = this.getFile();
        sheet.problemEl?.remove();
        try {
            await Promise.race([this.renderSheet(file, sheet, page, size), file.problem]);
        } catch (error) {
            // It is cancelled when the size changes and when the reader goes far away.
            if (this.isDestroyed || sheet.size !== size || error.name === "RenderingCancelledException") {
                return;
            }
            // It is drawn again when the reader comes back to this page.
            sheet.size = null;
            if (file.hasProblem) {
                // The problem was in another page.
                await this.drawSheet(page);
                return;
            }
            file.reportProblem(error);
            if (!sheet.paperEl) {
                sheet.problemEl = this.createEl("p", "problem");
                sheet.problemEl.setAttribute("role", "alert");
                sheet.problemEl.textContent = this.options.labels.problem;
                sheet.el.append(sheet.problemEl);
            }
        }
    }

    async renderSheet(file, sheet, number, size) {
        const pdf = await file.pdf;
        const page = await pdf.getPage(number);
        const { width, height } = page.getViewport({ scale: 1 });
        const scale = Math.min(this.pageWidth / width, this.pageHeight / height);
        const density = Math.min(
            Math.max(window.devicePixelRatio || 1, 1.5),
            2,
            Math.sqrt(MAX_CANVAS_PIXELS / (width * height)) / scale
        );
        if (sheet.size !== size || this.isDestroyed) {
            return;
        }
        const { canvas, task } = drawPage(page, scale * density);
        sheet.task = task;
        await task.promise;
        if (sheet.size !== size) {
            return;
        }
        if (!sheet.paperEl) {
            sheet.paperEl = this.createEl("div", "paper");
            sheet.paperEl.append(canvas);
            sheet.el.append(sheet.paperEl);
            sheet.el.classList.add("o_myndaris_flipbook_drawn");
        } else {
            sheet.paperEl.querySelector("canvas").replaceWith(canvas);
        }
        // Each page keeps its own proportions, in the middle of the space of the book.
        sheet.paperEl.style.width = `${((width * scale) / this.pageWidth) * 100}%`;
        sheet.paperEl.style.height = `${((height * scale) / this.pageHeight) * 100}%`;
        if (!sheet.isComplete) {
            const extraEls = [await this.getTextEl(page), ...(await this.getLinkEls(page))];
            sheet.paperEl.replaceChildren(sheet.paperEl.querySelector("canvas"), ...extraEls);
            sheet.isComplete = true;
        }
        page.cleanup();
    }

    /** The canvas is only an image: this is the text that the screen readers say. */
    async getTextEl(page) {
        const { items } = await page.getTextContent();
        const textEl = document.createElement("p");
        textEl.className = "visually-hidden";
        textEl.textContent = items.map((item) => item.str + (item.hasEOL ? " " : "")).join("");
        return textEl;
    }

    /** Return the links of the PDF, to other pages or to other websites, in their place over the page. */
    async getLinkEls(page) {
        const viewport = page.getViewport({ scale: 1 });
        const linkEls = [];
        for (const annotation of await page.getAnnotations()) {
            if (annotation.subtype !== "Link") {
                continue;
            }
            const linkEl = this.createEl("a", "link");
            linkEl.draggable = false;
            if (/^(https?|mailto|tel):/i.test(annotation.url || "")) {
                linkEl.href = annotation.url;
                linkEl.target = "_blank";
                linkEl.rel = "noopener nofollow";
                linkEl.title = annotation.url;
                linkEl.setAttribute("aria-label", annotation.url);
            } else {
                const number = await this.getLinkPage(annotation.dest);
                if (!number) {
                    continue;
                }
                linkEl.href = `${this.options.link}#page=${number}`;
                linkEl.dataset.flipbookPage = number;
                linkEl.title = this.getLabel("page", number);
                linkEl.setAttribute("aria-label", linkEl.title);
            }
            const [x1, y1, x2, y2] = viewport.convertToViewportRectangle(annotation.rect);
            const percent = (value, total) => `${(value / total) * 100}%`;
            linkEl.style.setProperty("--o-flipbook-x", percent(Math.min(x1, x2), viewport.width));
            linkEl.style.top = percent(Math.min(y1, y2), viewport.height);
            linkEl.style.width = percent(Math.abs(x2 - x1), viewport.width);
            linkEl.style.height = percent(Math.abs(y2 - y1), viewport.height);
            linkEls.push(linkEl);
        }
        return linkEls;
    }

    /** Return the number of the page where a link inside the PDF goes. */
    async getLinkPage(destination) {
        try {
            const target =
                typeof destination === "string" ? await this.pdf.getDestination(destination) : destination;
            const [reference] = target || [];
            if (Number.isInteger(reference)) {
                return reference + 1;
            }
            return reference && (await this.pdf.getPageIndex(reference)) + 1;
        } catch {
            return null; // The link of the PDF is broken.
        }
    }

    //--------------------------------------------------------------------------
    // Thumbnails
    //--------------------------------------------------------------------------

    toggleThumbs() {
        this.thumbsEl.hidden = !this.thumbsEl.hidden;
        if (!this.thumbsEl.firstChild) {
            this.buildThumbs();
        }
        this.getButton("thumbs").setAttribute("aria-expanded", !this.thumbsEl.hidden);
        if (this.isFull) {
            this.relayout();
        }
        this.update();
    }

    /** There is a button for each page, but only the ones on the screen are drawn. */
    buildThumbs() {
        this.thumbObserver = new IntersectionObserver(
            (entries) => {
                for (const { target, isIntersecting } of entries) {
                    this.thumbQueue[isIntersecting ? "add" : "delete"](target);
                }
                this.drawThumbs();
            },
            { root: this.thumbsEl, rootMargin: "100px" }
        );
        for (let page = 1; page <= this.pdf.numPages; page++) {
            const thumbEl = this.createEl("button", "thumb");
            thumbEl.type = "button";
            thumbEl.dataset.flipbookPage = page;
            thumbEl.setAttribute("aria-label", this.getLabel("page", page));
            const imageEl = this.createEl("span", "thumb_image");
            imageEl.style.width = `${Math.round(THUMB_WIDTH * Math.min(1.6, Math.max(1, this.ratio)))}px`;
            imageEl.style.aspectRatio = this.ratio;
            const numberEl = document.createElement("span");
            numberEl.textContent = page;
            thumbEl.append(imageEl, numberEl);
            this.thumbsEl.append(thumbEl);
            this.thumbObserver.observe(thumbEl);
        }
    }

    async drawThumbs() {
        if (this.isDrawingThumbs) {
            return;
        }
        this.isDrawingThumbs = true;
        while (this.thumbQueue.size && !this.isDestroyed) {
            const [thumbEl] = this.thumbQueue;
            this.thumbQueue.delete(thumbEl);
            this.thumbObserver.unobserve(thumbEl);
            const file = this.getFile();
            try {
                await Promise.race([this.drawThumb(file, thumbEl), file.problem]);
            } catch (error) {
                // Its number is still there. The next ones are tried again when the reader moves.
                file.reportProblem(error);
                break;
            }
        }
        this.isDrawingThumbs = false;
    }

    async drawThumb(file, thumbEl) {
        const pdf = await file.pdf;
        const page = await pdf.getPage(parseInt(thumbEl.dataset.flipbookPage));
        const { width, height } = page.getViewport({ scale: 1 });
        const imageEl = thumbEl.firstChild;
        const scale = Math.min(imageEl.clientWidth / width, imageEl.clientHeight / height);
        const { canvas, task } = drawPage(page, (scale || 0.1) * 2);
        await task.promise;
        imageEl.replaceChildren(canvas);
    }

    //--------------------------------------------------------------------------
    // Buttons, keys and gestures
    //--------------------------------------------------------------------------

    getButton(action) {
        return this.el.querySelector(`.o_myndaris_flipbook_bar [data-flipbook-action="${action}"]`);
    }

    /** Return the numbers of the pages on the screen, such as "4-5". */
    getPages() {
        const { first, last } = this.spread;
        return first === last ? `${first}` : `${first}-${last}`;
    }

    /** Update the bar and the thumbnails. */
    update() {
        const { first, last } = this.spread;
        const pages = this.getPages();
        this.inputEl.value = pages;
        const status = this.getLabel("status", pages);
        if (this.statusEl.textContent !== status) {
            this.statusEl.textContent = status;
        }
        // Not really disabled: the keyboard would lose its place on the last page.
        const limits = {
            previous: first === 1,
            next: last === this.pdf.numPages,
            zoom_out: this.zoom === ZOOMS[0],
            zoom_in: this.zoom === ZOOMS[ZOOMS.length - 1],
        };
        for (const [action, isOff] of Object.entries(limits)) {
            for (const el of this.el.querySelectorAll(`[data-flipbook-action="${action}"]`)) {
                el.setAttribute("aria-disabled", isOff);
            }
        }
        if (this.thumbsEl.hidden) {
            return;
        }
        this.drawThumbs();
        for (const thumbEl of this.thumbsEl.children) {
            const page = parseInt(thumbEl.dataset.flipbookPage);
            thumbEl.setAttribute("aria-current", page >= first && page <= last);
        }
        const thumbEl = this.thumbsEl.children[first - 1];
        const boxRect = this.thumbsEl.getBoundingClientRect();
        const rect = thumbEl.getBoundingClientRect();
        this.thumbsEl.scrollBy({
            left: rect.left + rect.width / 2 - boxRect.left - boxRect.width / 2,
            behavior: this.isReduced() ? "instant" : "smooth",
        });
    }

    onClick(ev) {
        if (this.isDragged && ev.detail && this.stageEl.contains(ev.target)) {
            // It is the end of a gesture that started on a link.
            ev.preventDefault();
            return;
        }
        const pageEl = ev.target.closest("[data-flipbook-page]");
        if (pageEl) {
            if (ev.ctrlKey || ev.metaKey || ev.shiftKey) {
                return; // Open the link in another tab.
            }
            ev.preventDefault();
            this.goTo(parseInt(pageEl.dataset.flipbookPage));
            return;
        }
        const action = ev.target.closest("[data-flipbook-action]")?.dataset.flipbookAction;
        switch (action) {
            case "previous":
                return this.move(-1);
            case "next":
                return this.move(1);
            case "zoom_in":
                return this.changeZoom(1);
            case "zoom_out":
                return this.changeZoom(-1);
            case "thumbs":
                return this.toggleThumbs();
            case "link":
                return this.copyLink();
            case "full":
                return this.toggleFull();
        }
    }

    onSubmit(ev) {
        ev.preventDefault();
        if (this.inputEl.value === this.getPages()) {
            return; // The Enter key has already sent the change.
        }
        const page = parseInt(this.inputEl.value);
        // A number that is too big goes to the last page.
        this.goTo(page > 0 ? Math.min(page, this.pdf.numPages) : 0);
    }

    /** @param {boolean} [isOutside] the focus is in another part of the page, where the keys have other uses */
    onKeydown(ev, isOutside = false) {
        if (
            ev.defaultPrevented ||
            ev.ctrlKey ||
            ev.altKey ||
            ev.metaKey ||
            ev.target.closest("input, textarea, select, [contenteditable='true'], [role='dialog'], .dropdown-menu, .carousel")
        ) {
            return;
        }
        const isZoomed = this.zoom > 1;
        const scroll = (x, y) => () => this.stageEl.scrollBy(x * KEY_SCROLL, y * KEY_SCROLL);
        const keys = {
            ArrowRight: isZoomed ? scroll(1, 0) : () => this.move(this.direction),
            ArrowLeft: isZoomed ? scroll(-1, 0) : () => this.move(-this.direction),
        };
        if (isZoomed && !isOutside) {
            Object.assign(keys, { ArrowDown: scroll(0, 1), ArrowUp: scroll(0, -1) });
        }
        if (!isOutside) {
            Object.assign(keys, {
                PageDown: () => this.move(1),
                PageUp: () => this.move(-1),
                Home: () => this.goTo(1),
                End: () => this.goTo(this.pdf.numPages),
                "+": () => this.changeZoom(1),
                "-": () => this.changeZoom(-1),
            });
            if (this.isFull) {
                keys.Escape = () => this.toggleFull();
            }
        }
        if (keys[ev.key]) {
            ev.preventDefault();
            keys[ev.key]();
        }
    }

    onPointerDown(ev) {
        this.pointer = null;
        this.isDragged = false;
        if (ev.isPrimary && !ev.button) {
            const { scrollLeft, scrollTop } = this.stageEl;
            this.pointer = { x: ev.clientX, y: ev.clientY, scrollLeft, scrollTop };
        }
    }

    /** With zoom, the mouse moves the page. On touch screens the browser already does it. */
    onPointerMove(ev) {
        if (!this.pointer || this.zoom === 1 || ev.pointerType !== "mouse") {
            return;
        }
        if (!(ev.buttons & 1)) {
            this.pointer = null; // The button was released on a scroll bar or outside the window.
            return;
        }
        const x = ev.clientX - this.pointer.x;
        const y = ev.clientY - this.pointer.y;
        if (!this.isDragged) {
            if (Math.hypot(x, y) < 4) {
                return;
            }
            this.isDragged = true;
            // The page also follows the mouse outside the viewer.
            this.stageEl.setPointerCapture(ev.pointerId);
        }
        this.stageEl.scrollLeft = this.pointer.scrollLeft - x;
        this.stageEl.scrollTop = this.pointer.scrollTop - y;
    }

    /** A swipe turns the page, and so does a click on one of the sides of the book. */
    onPointerUp(ev) {
        const { pointer } = this;
        this.pointer = null;
        if (!pointer || this.zoom > 1) {
            return;
        }
        const x = ev.clientX - pointer.x;
        const y = ev.clientY - pointer.y;
        if (Math.abs(x) > 40 && Math.abs(x) > Math.abs(y) * 1.5) {
            this.isDragged = true;
            this.move((x < 0 ? 1 : -1) * this.direction);
        } else if (
            Math.abs(x) < 8 &&
            Math.abs(y) < 8 &&
            ev.target.closest(".o_myndaris_flipbook_sheet") &&
            !ev.target.closest("a")
        ) {
            const rect = this.stageEl.getBoundingClientRect();
            const isRight = ev.clientX > rect.left + rect.width / 2;
            this.move(this.spread.first === 1 ? 1 : (isRight ? 1 : -1) * this.direction);
        }
    }

    async copyLink() {
        const url = new URL(this.options.link, location.href);
        url.hash = this.page > 1 ? `page=${this.page}` : "";
        try {
            await navigator.clipboard.writeText(url.href);
            this.showMessage(this.options.labels.copied);
        } catch {
            // Browsers do not let pages without https copy texts.
            this.showMessage(`${this.options.labels.copy} ${url.href}`, 15000);
        }
    }

    showMessage(text, time = 2500) {
        this.messageEl.textContent = text;
        this.messageEl.hidden = false;
        this.statusEl.textContent = text;
        clearTimeout(this.messageTimeout);
        this.messageTimeout = setTimeout(() => (this.messageEl.hidden = true), time);
    }

    //--------------------------------------------------------------------------
    // Tools
    //--------------------------------------------------------------------------

    createEl(tag, name) {
        const el = document.createElement(tag);
        el.className = `o_myndaris_flipbook_${name}`;
        return el;
    }

    getLabel(name, page) {
        return this.options.labels[name].replace("{page}", page).replace("{total}", this.pdf.numPages);
    }
}
