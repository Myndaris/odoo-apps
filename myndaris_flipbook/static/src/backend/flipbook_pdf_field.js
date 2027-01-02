import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { BinaryField, binaryField } from "@web/views/fields/binary/binary_field";
import { drawPage, loadPdf } from "../js/flipbook_pdf";

const COVER_SIZE = 1024;

/** Return the title that a file name suggests: "spring_catalog-2027.pdf" is "Spring catalog 2027". */
function getTitle(fileName) {
    const title = fileName.replace(/\.pdf$/i, "").replace(/[\s_-]+/g, " ").trim();
    return title.charAt(0).toUpperCase() + title.slice(1);
}

/** Return the first page of a PDF as a JPG image, in base64. */
async function getFirstPage(data) {
    const bytes = Uint8Array.from(atob(data), (char) => char.charCodeAt(0));
    const loadingTask = await loadPdf({ data: bytes });
    try {
        const pdf = await loadingTask.promise;
        const page = await pdf.getPage(1);
        const { width, height } = page.getViewport({ scale: 1 });
        const { canvas, task } = drawPage(page, COVER_SIZE / Math.max(width, height));
        await task.promise;
        return canvas.toDataURL("image/jpeg", 0.85).split(",")[1];
    } finally {
        loadingTask.destroy();
    }
}

/** File field that draws the first page of the PDF, to use it as the cover of the flipbook. */
export class FlipbookPdfField extends BinaryField {
    async update({ data, name, size }) {
        const { record } = this.props;
        const limit = record.data.max_size;
        if (data && size > limit * 1024 ** 2) {
            this.notification.add(
                _t(
                    "This PDF is too big: the limit is %(limit)s MB. Export it again with smaller images, or change the limit in Website > Configuration > Settings > PDF Flipbooks.",
                    { limit }
                ),
                { type: "danger" }
            );
            return;
        }
        await super.update({ data, name });
        const changes = { first_page: false };
        if (data) {
            try {
                changes.first_page = { filename: "cover.jpg", content: await getFirstPage(data) };
            } catch {
                this.notification.add(
                    _t("The first page of this PDF could not be drawn. Check that the file opens well, or add a cover."),
                    { type: "warning" }
                );
            }
            if (!record.data.name) {
                changes.name = getTitle(name || "");
            }
        }
        await record.update(changes);
    }
}

registry.category("fields").add("myndaris_flipbook_pdf", {
    ...binaryField,
    component: FlipbookPdfField,
    displayName: _t("PDF of a flipbook"),
});
