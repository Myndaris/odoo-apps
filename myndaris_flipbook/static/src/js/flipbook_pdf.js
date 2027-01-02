import { loadJS } from "@web/core/assets";

const PDFJS = "/web/static/lib/pdfjs";

/**
 * Open a PDF with the library that Odoo includes.
 *
 * @param {Object} source where it is, { url } or { data }, and other options of PDF.js
 * @returns {Promise<Object>} the loading task of PDF.js, with the document in its `promise`
 */
export async function loadPdf(source) {
    await loadJS(`${PDFJS}/build/pdf.js`, { type: "module" });
    const { pdfjsLib } = globalThis;
    pdfjsLib.GlobalWorkerOptions.workerSrc ||= `${PDFJS}/build/pdf.worker.js`;
    return pdfjsLib.getDocument({
        ...source,
        cMapUrl: `${PDFJS}/web/cmaps/`,
        cMapPacked: true,
        // Only ask for the parts of the file that the pages on the screen need.
        disableAutoFetch: true,
        disableStream: true,
        // A PDF can come from anywhere: never run code from it.
        isEvalSupported: false,
        enableXfa: false,
    });
}

/**
 * Draw a page on a new canvas.
 *
 * @param {Object} page of PDF.js
 * @param {number} scale
 * @returns {{canvas: HTMLCanvasElement, task: Object}} the drawing is finished when `task.promise` is resolved
 */
export function drawPage(page, scale) {
    const viewport = page.getViewport({ scale });
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.floor(viewport.width));
    canvas.height = Math.max(1, Math.floor(viewport.height));
    const canvasContext = canvas.getContext("2d", { alpha: false });
    return { canvas, task: page.render({ canvasContext, viewport }) };
}
