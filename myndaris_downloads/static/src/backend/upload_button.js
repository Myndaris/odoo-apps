import { Component, onMounted, onWillUnmount, useRef, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { DropArea } from "./drop_area";

/** Button of the list of documents to upload several files. They can also be dropped anywhere on the list. */
export class DownloadsUploadButton extends Component {
    static template = "myndaris_downloads.UploadButton";
    static props = { categoryId: { optional: true }, load: Function };

    setup() {
        this.http = useService("http");
        this.notification = useService("notification");
        this.buttonRef = useRef("button");
        this.inputRef = useRef("input");
        this.state = useState({ total: 0, done: 0 });
        onMounted(() => {
            const areaEl = this.buttonRef.el.closest(".o_action") || this.buttonRef.el.parentElement;
            this.dropArea = new DropArea(areaEl, _t("Drop your files here to create the documents"), (files) =>
                this.upload(files)
            );
        });
        onWillUnmount(() => this.dropArea.destroy());
    }

    onClick() {
        this.inputRef.el.click();
    }

    async onChange() {
        const files = [...this.inputRef.el.files];
        this.inputRef.el.value = ""; // So that the same file can be chosen again.
        await this.upload(files);
    }

    /** Send the files one by one, so that a wrong one does not stop the rest. */
    async upload(files) {
        if (!files.length || this.state.total) {
            return;
        }
        Object.assign(this.state, { total: files.length, done: 0 });
        let created = 0;
        for (const file of files) {
            try {
                const result = await this.http.post("/myndaris_downloads/upload", {
                    csrf_token: odoo.csrf_token,
                    category_id: this.props.categoryId || "",
                    ufile: [file],
                });
                created += result.created;
                result.errors.forEach((error) => this.showError(error));
            } catch {
                this.showError(
                    _t("%s could not be uploaded. It can be too big, or the connection has failed.", file.name)
                );
            }
            this.state.done++;
        }
        Object.assign(this.state, { total: 0, done: 0 });
        if (created) {
            this.notification.add(
                _t("Documents created: %s. Review them, and publish them when they are ready.", created),
                { type: "success" }
            );
            await this.props.load();
        }
    }

    showError(message) {
        this.notification.add(message, { type: "danger", sticky: true });
    }
}
